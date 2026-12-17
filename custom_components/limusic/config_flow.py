"""Config flow: join the group with a pairing code from a Limusic device."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import (
    CannotConnect,
    InvalidCode,
    LimusicError,
    claim_code,
    split_invite,
)
from .const import CONF_CODE, CONF_DEVICE_ID, CONF_SECRET, CONF_SERVER, DOMAIN


def _unique_id(secret: str) -> str:
    """One entry per group, without keeping the secret in the registry."""
    return hashlib.sha256(secret.encode()).hexdigest()[:16]


class LimusicConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for a pairing code, trade it for the group's secret."""

    VERSION = 1

    async def _claim(
        self, code_input: str, server_input: str | None
    ) -> tuple[dict[str, str], tuple[str, str] | None]:
        """Returns (errors, (server, secret))."""
        try:
            code, server = split_invite(code_input, server_input)
        except ValueError:
            return {CONF_SERVER: "invalid_server"}, None
        if not code:
            return {CONF_CODE: "invalid_code"}, None
        try:
            secret = await claim_code(async_get_clientsession(self.hass), server, code)
        except InvalidCode:
            return {"base": "invalid_code"}, None
        except CannotConnect:
            return {"base": "cannot_connect"}, None
        except LimusicError:
            return {"base": "unknown"}, None
        return {}, (server, secret)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The pairing code, and optionally the server."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, claimed = await self._claim(
                user_input[CONF_CODE], user_input.get(CONF_SERVER)
            )
            if claimed is not None:
                server, secret = claimed
                await self.async_set_unique_id(_unique_id(secret))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Limusic",
                    data={
                        CONF_SERVER: server,
                        CONF_SECRET: secret,
                        CONF_DEVICE_ID: str(uuid.uuid4()),
                    },
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CODE): str,
                    vol.Optional(CONF_SERVER, default=""): str,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The group was unlinked: ask for a new pairing code."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """New code for the same server."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, claimed = await self._claim(
                user_input[CONF_CODE], entry.data[CONF_SERVER]
            )
            if claimed is not None:
                server, secret = claimed
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=_unique_id(secret),
                    data_updates={CONF_SERVER: server, CONF_SECRET: secret},
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_CODE): str}),
            errors=errors,
        )
