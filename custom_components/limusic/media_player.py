"""Media player: what the Limusic group plays, with controls."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    RepeatMode,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LimusicConfigEntry
from .client import LimusicError
from .entity import LimusicEntity

REPEAT_FROM_RELAY = {"off": RepeatMode.OFF, "all": RepeatMode.ALL, "one": RepeatMode.ONE}
REPEAT_TO_RELAY = {mode: name for name, mode in REPEAT_FROM_RELAY.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LimusicConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player."""
    async_add_entities([LimusicMediaPlayer(entry)])


class LimusicMediaPlayer(LimusicEntity, MediaPlayerEntity):
    """The group's player. Controls go to whichever device is playing."""

    _attr_name = None
    _attr_media_content_type = MediaType.MUSIC
    _attr_supported_features = (
        MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
        | MediaPlayerEntityFeature.SEEK
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.SHUFFLE_SET
        | MediaPlayerEntityFeature.REPEAT_SET
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    def __init__(self, entry: LimusicConfigEntry) -> None:
        super().__init__(entry, "media_player")

    # --- state --------------------------------------------------------------------------------

    @property
    def state(self) -> MediaPlayerState:
        """Playing, paused, or idle when nothing is loaded."""
        state = self._client.state
        if state.track is None:
            return MediaPlayerState.IDLE
        return MediaPlayerState.PLAYING if state.is_playing else MediaPlayerState.PAUSED

    @property
    def media_content_id(self) -> str | None:
        track = self._client.state.track
        return track.id or None if track else None

    @property
    def media_title(self) -> str | None:
        track = self._client.state.track
        return track.title if track else None

    @property
    def media_artist(self) -> str | None:
        track = self._client.state.track
        return track.artist or None if track else None

    @property
    def media_image_url(self) -> str | None:
        track = self._client.state.track
        return track.thumbnail if track else None

    @property
    def media_image_remotely_accessible(self) -> bool:
        """The cover is a public URL, so the browser can load it itself."""
        return True

    @property
    def media_duration(self) -> int | None:
        track = self._client.state.track
        return track.duration_ms // 1000 if track and track.duration_ms > 0 else None

    @property
    def media_position(self) -> int | None:
        state = self._client.state
        return state.position_ms // 1000 if state.track else None

    @property
    def media_position_updated_at(self) -> datetime | None:
        state = self._client.state
        return state.position_updated_at if state.track else None

    @property
    def media_playlist(self) -> str | None:
        return self._client.state.source

    @property
    def volume_level(self) -> float | None:
        return self._client.state.volume

    @property
    def shuffle(self) -> bool | None:
        return self._client.state.shuffle

    @property
    def repeat(self) -> RepeatMode | None:
        repeat = self._client.state.repeat
        return REPEAT_FROM_RELAY.get(repeat) if repeat else None

    @property
    def source(self) -> str | None:
        return self.active_label()

    @property
    def source_list(self) -> list[str]:
        return list(self.device_labels())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self._client.state
        return {
            "upcoming": [f"{t.artist} - {t.title}" if t.artist else t.title for t in state.upcoming],
            "last_error": state.last_error,
        }

    # --- controls -----------------------------------------------------------------------------

    async def _remote(self, action: dict[str, Any], to: str | None = None) -> None:
        try:
            await self._client.send_remote(action, to)
        except LimusicError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_media_play(self) -> None:
        await self._remote({"kind": "play"})

    async def async_media_pause(self) -> None:
        await self._remote({"kind": "pause"})

    async def async_media_next_track(self) -> None:
        await self._remote({"kind": "next"})

    async def async_media_previous_track(self) -> None:
        await self._remote({"kind": "previous"})

    async def async_media_seek(self, position: float) -> None:
        await self._remote({"kind": "seek", "position_ms": max(0, int(position * 1000))})

    async def async_set_volume_level(self, volume: float) -> None:
        volume = min(1.0, max(0.0, volume))
        await self._remote({"kind": "set_volume", "volume": volume})
        # Not every player echoes its volume back to the group, so show what was asked for.
        self._client.state.volume = volume
        self.async_write_ha_state()

    async def async_set_shuffle(self, shuffle: bool) -> None:
        await self._remote({"kind": "set_shuffle", "on": shuffle})

    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        await self._remote({"kind": "set_repeat", "mode": REPEAT_TO_RELAY[repeat]})

    async def async_select_source(self, source: str) -> None:
        """Move the playback to another device of the group."""
        device_id = self.device_labels().get(source)
        if device_id is None:
            raise HomeAssistantError(f"Unknown or offline device: {source}")
        if device_id == self._client.state.host_id:
            return
        await self._remote({"kind": "take_over"}, to=device_id)
