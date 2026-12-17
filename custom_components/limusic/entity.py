"""Base entity for Limusic."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from . import LimusicConfigEntry
from .client import LimusicClient
from .const import DOMAIN


class LimusicEntity(Entity):
    """Pushes its state whenever the client gets news."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: LimusicConfigEntry, key: str) -> None:
        self._client: LimusicClient = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Limusic",
            manufacturer="Limusic",
        )

    async def async_added_to_hass(self) -> None:
        """Listen for state changes."""
        self.async_on_remove(self._client.add_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Unavailable while the relay is not reachable."""
        return self._client.state.connected

    def device_labels(self) -> dict[str, str]:
        """Label -> device id of the other devices that are online (not Home Assistant).

        Two devices with the same name get a short id so the labels stay unique.
        """
        state = self._client.state
        others = [
            d
            for d in state.devices.values()
            if d.id != self._client.device_id and d.connected
        ]
        names = [d.name for d in others]
        labels: dict[str, str] = {}
        for device in others:
            label = device.name
            if names.count(device.name) > 1:
                label = f"{device.name} ({device.id[:4]})"
            labels[label] = device.id
        return labels

    def active_label(self) -> str | None:
        """Label of the device that is playing, if any."""
        host = self._client.state.host_id
        for label, device_id in self.device_labels().items():
            if device_id == host:
                return label
        return None
