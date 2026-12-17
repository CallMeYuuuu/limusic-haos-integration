"""Select: where the music plays."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LimusicConfigEntry
from .client import LimusicError
from .entity import LimusicEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LimusicConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the device select."""
    async_add_entities([LimusicPlaybackDevice(entry)])


class LimusicPlaybackDevice(LimusicEntity, SelectEntity):
    """Pick the device of the group that should play."""

    _attr_translation_key = "playback_device"

    def __init__(self, entry: LimusicConfigEntry) -> None:
        super().__init__(entry, "playback_device")

    @property
    def options(self) -> list[str]:
        return list(self.device_labels())

    @property
    def current_option(self) -> str | None:
        return self.active_label()

    async def async_select_option(self, option: str) -> None:
        """Ask the chosen device to take over what is playing."""
        device_id = self.device_labels().get(option)
        if device_id is None:
            raise HomeAssistantError(f"Unknown or offline device: {option}")
        if device_id == self._client.state.host_id:
            return
        try:
            await self._client.send_remote({"kind": "take_over"}, to=device_id)
        except LimusicError as err:
            raise HomeAssistantError(str(err)) from err
