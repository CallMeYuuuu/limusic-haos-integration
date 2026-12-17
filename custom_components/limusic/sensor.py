"""Sensor: which device plays."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LimusicConfigEntry
from .entity import LimusicEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LimusicConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor."""
    async_add_entities([LimusicActiveDevice(entry)])


class LimusicActiveDevice(LimusicEntity, SensorEntity):
    """The device that is playing, or played last."""

    _attr_translation_key = "active_device"

    def __init__(self, entry: LimusicConfigEntry) -> None:
        super().__init__(entry, "active_device")

    @property
    def native_value(self) -> str | None:
        return self.active_label()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"devices": list(self.device_labels())}
