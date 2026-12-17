"""Limusic device-link client.

Speaks the JSON-over-WebSocket protocol of the Limusic sync relay (`crates/listen-protocol`).
This module has no Home Assistant imports so it can be tested on its own.

Home Assistant joins the user's link as one more device. It only watches and sends remote
controls: it must never send a `playback` message, because a `change_track` that is playing would
make this device the player of the whole group.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

DEFAULT_SERVER = "wss://sync.limusic.app/ws"
PING_INTERVAL = 25
RECEIVE_TIMEOUT = 80
RECONNECT_MIN = 2
RECONNECT_MAX = 60
CLAIM_TIMEOUT = 10
UPCOMING_TRACKS = 10


class LimusicError(Exception):
    """Base error."""


class CannotConnect(LimusicError):
    """The relay is not reachable."""


class InvalidCode(LimusicError):
    """The pairing code is wrong or expired."""


class AuthError(LimusicError):
    """The link secret is no longer valid (group unlinked)."""


def normalize_server(value: str | None) -> str:
    """Turn what a user typed into a ws(s) URL.

    Empty means the default relay, a bare host means `wss://host/ws` (like the apps do).
    """
    value = (value or "").strip()
    if not value:
        return DEFAULT_SERVER
    if "://" not in value:
        value = "wss://" + value
    scheme, rest = value.split("://", 1)
    scheme = {"http": "ws", "https": "wss"}.get(scheme.lower(), scheme.lower())
    if scheme not in ("ws", "wss"):
        raise ValueError(f"unsupported scheme {scheme!r}")
    host, _, path = rest.partition("/")
    if not host:
        raise ValueError("missing host")
    path = path.strip("/")
    return f"{scheme}://{host}/{path or 'ws'}"


def split_invite(code: str, server: str | None) -> tuple[str, str]:
    """`CODE` or `CODE@host` plus an optional server field -> (CODE, ws url)."""
    code_part, _, host = (code or "").strip().partition("@")
    code_part = "".join(c for c in code_part if c.isalnum()).upper()
    chosen = (server or "").strip() or host
    return code_part, normalize_server(chosen)


async def claim_code(session: aiohttp.ClientSession, server: str, code: str) -> str:
    """Trade a pairing code for the link secret (one code per connection)."""
    try:
        async with asyncio.timeout(CLAIM_TIMEOUT):
            async with session.ws_connect(server) as ws:
                await ws.send_json({"type": "pair_claim", "code": code})
                async for msg in ws:
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        continue
                    data = msg.json()
                    kind = data.get("type")
                    if kind == "paired":
                        return str(data["secret"])
                    if kind == "error":
                        if data.get("code") == "pair_code_invalid":
                            raise InvalidCode(data.get("message", ""))
                        raise LimusicError(data.get("message", "error"))
    except (TimeoutError, aiohttp.ClientError, OSError) as err:
        raise CannotConnect(str(err)) from err
    raise CannotConnect("connection closed before the relay answered")


@dataclass
class Track:
    """A track as the relay carries it."""

    id: str = ""
    title: str = ""
    artist: str = ""
    thumbnail: str | None = None
    duration_ms: int = 0

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> Track | None:
        if not isinstance(data, dict):
            return None
        return cls(
            id=str(data.get("id") or ""),
            title=str(data.get("title") or ""),
            artist=str(data.get("artist") or ""),
            thumbnail=data.get("thumbnail") or None,
            duration_ms=int(data.get("duration_ms") or 0),
        )


@dataclass
class Device:
    """A device of the link."""

    id: str
    name: str
    connected: bool = True


@dataclass
class LimusicState:
    """Everything Home Assistant shows."""

    connected: bool = False
    devices: dict[str, Device] = field(default_factory=dict)
    host_id: str = ""
    track: Track | None = None
    is_playing: bool = False
    position_ms: int = 0
    position_updated_at: datetime | None = None
    volume: float | None = None
    shuffle: bool | None = None
    repeat: str | None = None
    source: str | None = None
    upcoming: list[Track] = field(default_factory=list)
    last_error: str | None = None


class LimusicClient:
    """Keeps one connection to the relay, joined to the link, and reconnects on its own."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        server: str,
        secret: str,
        device_id: str,
        name: str,
    ) -> None:
        self._session = session
        self.server = server
        self._secret = secret
        self.device_id = device_id
        self.name = name
        self.state = LimusicState()
        self._listeners: list[Callable[[], None]] = []
        self._on_fatal: Callable[[str], None] | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._backoff = RECONNECT_MIN

    # --- wiring -------------------------------------------------------------------------------

    def add_listener(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Call `callback` after every state change. Returns the remover."""
        self._listeners.append(callback)

        def remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return remove

    def set_fatal_callback(self, callback: Callable[[str], None]) -> None:
        """Called once when the secret is no longer valid."""
        self._on_fatal = callback

    def _notify(self) -> None:
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Limusic listener failed")

    # --- lifecycle ----------------------------------------------------------------------------

    def start(self) -> None:
        """Start the connection loop in the background."""
        if self._task is None:
            self._stopping = False
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        """Close the connection and stop reconnecting."""
        self._stopping = True
        ws = self._ws
        if ws is not None and not ws.closed:
            await ws.close()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        while not self._stopping:
            try:
                await self._connection()
            except AuthError as err:
                self._set_disconnected()
                _LOGGER.warning("Limusic link is no longer valid: %s", err)
                if self._on_fatal is not None:
                    self._on_fatal(str(err))
                return
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Limusic connection lost: %s", err)
            self._set_disconnected()
            if self._stopping:
                return
            await asyncio.sleep(self._backoff)
            self._backoff = min(self._backoff * 2, RECONNECT_MAX)

    def _set_disconnected(self) -> None:
        self._ws = None
        if self.state.connected:
            self.state.connected = False
            self._notify()

    async def _connection(self) -> None:
        async with self._session.ws_connect(self.server) as ws:
            self._ws = ws
            await ws.send_json(
                {
                    "type": "join_link",
                    "secret": self._secret,
                    "device_id": self.device_id,
                    "name": self.name,
                }
            )
            pinger = asyncio.get_running_loop().create_task(self._ping(ws))
            try:
                while True:
                    msg = await ws.receive(timeout=RECEIVE_TIMEOUT)
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            data = msg.json()
                        except ValueError:
                            continue
                        if isinstance(data, dict):
                            self.handle(data)
                    elif msg.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSING,
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.ERROR,
                    ):
                        return
            finally:
                pinger.cancel()

    async def _ping(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while not ws.closed:
            await asyncio.sleep(PING_INTERVAL)
            try:
                await ws.send_json({"type": "ping"})
            except (ConnectionError, aiohttp.ClientError):
                return

    # --- controls -----------------------------------------------------------------------------

    async def send_remote(self, action: dict[str, Any], to: str | None = None) -> None:
        """Send a control. Without `to` it goes to the device that is playing."""
        ws = self._ws
        if ws is None or ws.closed or not self.state.connected:
            raise CannotConnect("not connected to the Limusic relay")
        message: dict[str, Any] = {"type": "remote", "action": action}
        if to:
            message["to"] = to
        await ws.send_json(message)

    # --- incoming -----------------------------------------------------------------------------

    def handle(self, data: dict[str, Any]) -> None:
        """Apply one server message to the state."""
        kind = data.get("type")
        state = self.state
        changed = True
        if kind == "link_joined":
            self._backoff = RECONNECT_MIN
            state.connected = True
            state.last_error = None
            self._apply_room(data.get("state") or {})
            if data.get("status") is not None:
                self._apply_status(data["status"])
        elif kind == "sync_state":
            self._apply_room(data.get("state") or {})
        elif kind == "sync_playback":
            self._apply_playback(data)
        elif kind == "link_status":
            self._apply_status(data.get("status"))
        elif kind == "host_changed":
            state.host_id = str(data.get("host_id") or "")
        elif kind == "user_joined":
            user = data.get("user") or {}
            if user.get("user_id"):
                state.devices[user["user_id"]] = Device(
                    user["user_id"],
                    str(user.get("username") or user["user_id"]),
                    bool(user.get("is_connected", True)),
                )
        elif kind == "user_left":
            state.devices.pop(str(data.get("user_id")), None)
        elif kind in ("user_disconnected", "user_reconnected"):
            device = state.devices.get(str(data.get("user_id")))
            if device is not None:
                device.connected = kind == "user_reconnected"
        elif kind == "kicked":
            raise AuthError(str(data.get("reason") or "unlinked"))
        elif kind == "error":
            code = str(data.get("code") or "")
            if code == "bad_secret":
                raise AuthError("bad_secret")
            state.last_error = code or str(data.get("message") or "error")
            _LOGGER.warning("Limusic relay: %s (%s)", data.get("message"), code)
        else:
            changed = False
        if changed:
            self._notify()

    def _apply_room(self, room: dict[str, Any]) -> None:
        state = self.state
        state.host_id = str(room.get("host_id") or "")
        state.devices = {
            u["user_id"]: Device(
                u["user_id"],
                str(u.get("username") or u["user_id"]),
                bool(u.get("is_connected", True)),
            )
            for u in room.get("users") or []
            if u.get("user_id")
        }
        state.track = Track.from_json(room.get("current_track"))
        state.is_playing = bool(room.get("is_playing"))
        self._set_position(int(room.get("position_ms") or 0))
        if room.get("volume") is not None:
            state.volume = float(room["volume"])
        if room.get("shuffle") is not None:
            state.shuffle = bool(room["shuffle"])
        if room.get("repeat"):
            state.repeat = str(room["repeat"])

    def _set_position(self, position_ms: int) -> None:
        self.state.position_ms = max(0, position_ms)
        self.state.position_updated_at = datetime.now(UTC)

    def _apply_playback(self, data: dict[str, Any]) -> None:
        state = self.state
        kind = data.get("kind")
        if kind == "play":
            state.is_playing = True
            self._set_position(int(data.get("position_ms") or 0))
        elif kind == "pause":
            state.is_playing = False
            self._set_position(int(data.get("position_ms") or 0))
        elif kind == "seek":
            self._set_position(int(data.get("position_ms") or 0))
        elif kind == "change_track":
            state.track = Track.from_json(data.get("track"))
            state.is_playing = bool(data.get("playing"))
            self._set_position(int(data.get("position_ms") or 0))
        elif kind == "set_volume":
            state.volume = float(data.get("volume") or 0.0)
        if data.get("shuffle") is not None:
            state.shuffle = bool(data["shuffle"])
        if data.get("repeat"):
            state.repeat = str(data["repeat"])

    def _apply_status(self, status: Any) -> None:
        if not isinstance(status, dict):
            return
        state = self.state
        if status.get("shuffle") is not None:
            state.shuffle = bool(status["shuffle"])
        if status.get("repeat"):
            state.repeat = str(status["repeat"])
        state.source = status.get("source") or None
        items = status.get("items") or []
        current = int(status.get("current") or 0)
        upcoming = [Track.from_json(i) for i in items[current + 1 : current + 1 + UPCOMING_TRACKS]]
        state.upcoming = [t for t in upcoming if t is not None]
