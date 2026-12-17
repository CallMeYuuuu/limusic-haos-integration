"""The Limusic integration: watch and control a Limusic device-link group."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import LimusicClient
from .const import CONF_DEVICE_ID, CONF_SECRET, CONF_SERVER, DEVICE_NAME

PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SELECT, Platform.SENSOR]

type LimusicConfigEntry = ConfigEntry[LimusicClient]


async def async_setup_entry(hass: HomeAssistant, entry: LimusicConfigEntry) -> bool:
    """Join the group and set up the entities."""
    client = LimusicClient(
        async_get_clientsession(hass),
        entry.data[CONF_SERVER],
        entry.data[CONF_SECRET],
        entry.data[CONF_DEVICE_ID],
        DEVICE_NAME,
    )

    def _unlinked(_reason: str) -> None:
        # The group was unlinked or the secret is gone: ask for a new pairing code.
        entry.async_start_reauth(hass)

    client.set_fatal_callback(_unlinked)
    entry.runtime_data = client
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Entities start unavailable and fill in as soon as the relay answers; setup never waits for it.
    client.start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LimusicConfigEntry) -> bool:
    """Leave the group's socket and remove the entities."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.stop()
    return unloaded
