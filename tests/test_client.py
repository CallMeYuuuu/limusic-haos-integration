"""Tests for the device-link client against a fake relay.

The wire lines are the ones `crates/listen-protocol` pins in its `device_link_lines` test.
`client.py` is loaded by path so the tests don't need Home Assistant installed.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

_PATH = Path(__file__).parents[1] / "custom_components" / "limusic" / "client.py"
_spec = importlib.util.spec_from_file_location("limusic_client", _PATH)
client_mod = importlib.util.module_from_spec(_spec)
sys.modules["limusic_client"] = client_mod
_spec.loader.exec_module(client_mod)

SECRET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQ"
ME = "0b6e1f9a-3c2d-4e5f-8a7b-9c0d1e2f3a4b"
PHONE = "phone-1"
PC = "pc-1"

TRACK = {
    "id": "dQw4w9WgXcQ",
    "title": "Song",
    "artist": "Artist",
    "thumbnail": "https://img/x.jpg",
    "duration_ms": 180000,
}


def room(**kw):
    base = {
        "room_code": "",
        "host_id": PHONE,
        "users": [
            {"user_id": ME, "username": "Home Assistant", "is_host": False, "is_connected": True},
            {"user_id": PHONE, "username": "Pixel", "is_host": True, "is_connected": True},
            {"user_id": PC, "username": "Desktop", "is_host": False, "is_connected": True},
        ],
        "current_track": TRACK,
        "is_playing": True,
        "position_ms": 42000,
        "last_update_ms": 1,
        "volume": 0.5,
        "queue": [],
    }
    base.update(kw)
    return base


class Relay:
    """A scripted relay: records what clients send and runs a handler per connection."""

    def __init__(self, script):
        self.received: list[dict] = []
        self.connections = 0
        self.script = script
        self.app = web.Application()
        self.app.router.add_get("/ws", self._handle)
        self.server = TestServer(self.app)

    async def _handle(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections += 1
        await self.script(self, ws, self.connections)
        return ws

    async def recv(self, ws):
        msg = await ws.receive_json()
        self.received.append(msg)
        return msg

    @property
    def url(self):
        return f"ws://{self.server.host}:{self.server.port}/ws"

    async def __aenter__(self):
        await self.server.start_server()
        return self

    async def __aexit__(self, *exc):
        await self.server.close()


async def wait_for(predicate, timeout=3.0):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


# --- helpers ------------------------------------------------------------------------------------


def test_normalize_server():
    n = client_mod.normalize_server
    assert n("") == client_mod.DEFAULT_SERVER
    assert n(None) == client_mod.DEFAULT_SERVER
    assert n("sync.example.com") == "wss://sync.example.com/ws"
    assert n("ws://10.0.20.102:8080") == "ws://10.0.20.102:8080/ws"
    assert n("wss://host/ws") == "wss://host/ws"
    assert n("https://host") == "wss://host/ws"
    assert n("wss://host/relay/") == "wss://host/relay"
    with pytest.raises(ValueError):
        n("ftp://host")
    with pytest.raises(ValueError):
        n("wss:///ws")


def test_split_invite():
    s = client_mod.split_invite
    assert s("k7qx2m", None) == ("K7QX2M", client_mod.DEFAULT_SERVER)
    assert s(" K7Q-X2M ", "") == ("K7QX2M", client_mod.DEFAULT_SERVER)
    assert s("K7QX2M@sync.example.com", "") == ("K7QX2M", "wss://sync.example.com/ws")
    assert s("K7QX2M@a.b", "ws://10.0.0.5:8080") == ("K7QX2M", "ws://10.0.0.5:8080/ws")


# --- claim --------------------------------------------------------------------------------------


async def test_claim_ok():
    async def script(relay, ws, n):
        msg = await relay.recv(ws)
        assert msg == {"type": "pair_claim", "code": "K7QX2M"}
        await ws.send_json({"type": "paired", "secret": SECRET})

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        assert await client_mod.claim_code(session, relay.url, "K7QX2M") == SECRET


async def test_claim_wrong_code():
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json(
            {"type": "error", "code": "pair_code_invalid", "message": "That code is wrong or expired."}
        )

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        with pytest.raises(client_mod.InvalidCode):
            await client_mod.claim_code(session, relay.url, "NOPE00")


async def test_claim_unreachable():
    async with aiohttp.ClientSession() as session:
        with pytest.raises(client_mod.CannotConnect):
            await client_mod.claim_code(session, "ws://127.0.0.1:1/ws", "K7QX2M")


async def test_claim_closed_without_answer():
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.close()

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        with pytest.raises(client_mod.CannotConnect):
            await client_mod.claim_code(session, relay.url, "K7QX2M")


# --- state --------------------------------------------------------------------------------------


def make_client(session, url):
    return client_mod.LimusicClient(session, url, SECRET, ME, "Home Assistant")


async def test_join_and_state():
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json(
            {
                "type": "link_joined",
                "state": room(),
                "status": {
                    "items": [dict(TRACK, id=str(i), title=f"t{i}") for i in range(4)],
                    "offset": 0,
                    "current": 1,
                    "shuffle": True,
                    "repeat": "all",
                    "source": "Mix",
                },
            }
        )
        async for _ in ws:
            pass

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        c = make_client(session, relay.url)
        c.start()
        await wait_for(lambda: c.state.connected)
        assert relay.received[0] == {
            "type": "join_link",
            "secret": SECRET,
            "device_id": ME,
            "name": "Home Assistant",
        }
        s = c.state
        assert s.host_id == PHONE
        assert s.track.title == "Song" and s.track.duration_ms == 180000
        assert s.is_playing and s.position_ms == 42000 and s.volume == 0.5
        assert s.position_updated_at is not None
        assert s.shuffle is True and s.repeat == "all" and s.source == "Mix"
        assert [t.title for t in s.upcoming] == ["t2", "t3"]
        assert {d.name for d in s.devices.values()} == {"Home Assistant", "Pixel", "Desktop"}
        await c.stop()
        assert not any(m.get("type") == "playback" for m in relay.received)


async def test_playback_updates_and_devices():
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json({"type": "link_joined", "state": room(is_playing=False)})
        await ws.send_json({"type": "sync_playback", "kind": "play", "position_ms": 1000, "server_time_ms": 5})
        await ws.send_json({"type": "sync_playback", "kind": "seek", "position_ms": 61000})
        await ws.send_json({"type": "sync_playback", "kind": "pause", "position_ms": 62000})
        await ws.send_json(
            {
                "type": "sync_playback",
                "kind": "change_track",
                "position_ms": 0,
                "track": dict(TRACK, title="Next", thumbnail=None),
                "playing": True,
            }
        )
        await ws.send_json({"type": "host_changed", "host_id": PC})
        await ws.send_json({"type": "user_disconnected", "user_id": PHONE})
        await ws.send_json(
            {"type": "user_joined", "user": {"user_id": "t", "username": "Tablet", "is_host": False, "is_connected": True}}
        )
        await ws.send_json({"type": "user_left", "user_id": PC})
        async for _ in ws:
            pass

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        c = make_client(session, relay.url)
        c.start()
        await wait_for(lambda: "t" in c.state.devices)
        await wait_for(lambda: PC not in c.state.devices)
        s = c.state
        assert s.track.title == "Next" and s.track.thumbnail is None
        assert s.is_playing and s.position_ms == 0
        assert s.host_id == PC
        assert s.devices[PHONE].connected is False
        await c.stop()


async def test_pause_keeps_position():
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json({"type": "link_joined", "state": room()})
        await ws.send_json({"type": "sync_playback", "kind": "pause", "position_ms": 62000})
        async for _ in ws:
            pass

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        c = make_client(session, relay.url)
        c.start()
        await wait_for(lambda: c.state.connected and not c.state.is_playing)
        assert c.state.position_ms == 62000
        await c.stop()


# --- controls -----------------------------------------------------------------------------------


async def test_send_remote():
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json({"type": "link_joined", "state": room()})
        async for msg in ws:
            relay.received.append(msg.json())

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        c = make_client(session, relay.url)
        c.start()
        await wait_for(lambda: c.state.connected)
        await c.send_remote({"kind": "seek", "position_ms": 61000})
        await c.send_remote({"kind": "take_over"}, to=PC)
        await wait_for(lambda: len(relay.received) >= 3)
        assert relay.received[1] == {"type": "remote", "action": {"kind": "seek", "position_ms": 61000}}
        assert relay.received[2] == {"type": "remote", "action": {"kind": "take_over"}, "to": PC}
        await c.stop()


async def test_send_remote_while_offline():
    async with aiohttp.ClientSession() as session:
        c = make_client(session, "ws://127.0.0.1:1/ws")
        with pytest.raises(client_mod.CannotConnect):
            await c.send_remote({"kind": "play"})


async def test_relay_error_is_kept():
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json({"type": "link_joined", "state": room()})
        await ws.send_json({"type": "error", "code": "no_player", "message": "No other device is playing right now."})
        async for _ in ws:
            pass

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        c = make_client(session, relay.url)
        c.start()
        await wait_for(lambda: c.state.last_error == "no_player")
        assert c.state.connected
        await c.stop()


# --- lifecycle ----------------------------------------------------------------------------------


async def test_reconnects_and_marks_unavailable(monkeypatch):
    monkeypatch.setattr(client_mod, "RECONNECT_MIN", 0.05)

    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json({"type": "link_joined", "state": room(position_ms=1000 * n)})
        if n == 1:
            await ws.close()
            return
        async for _ in ws:
            pass

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        c = make_client(session, relay.url)
        c._backoff = 0.05
        seen = []
        c.add_listener(lambda: seen.append(c.state.connected))
        c.start()
        await wait_for(lambda: relay.connections >= 2 and c.state.connected)
        assert False in seen  # went unavailable in between
        assert c.state.position_ms == 2000
        await c.stop()


@pytest.mark.parametrize(
    "line",
    [
        {"type": "kicked", "reason": "unlinked"},
        {"type": "error", "code": "bad_secret", "message": "That link isn't valid."},
    ],
)
async def test_unlinked_is_fatal(line):
    async def script(relay, ws, n):
        await relay.recv(ws)
        await ws.send_json(line)
        async for _ in ws:
            pass

    async with Relay(script) as relay, aiohttp.ClientSession() as session:
        c = make_client(session, relay.url)
        reasons = []
        c.set_fatal_callback(reasons.append)
        c.start()
        await wait_for(lambda: reasons)
        assert not c.state.connected
        await asyncio.sleep(0.2)
        assert relay.connections == 1  # no retry with a dead secret
        await c.stop()
