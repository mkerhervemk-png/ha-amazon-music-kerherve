"""Legacy session or experimental local, pinned browser companion."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import AmazonMusicApi, AmazonMusicAuthError, AmazonMusicError, clean_cookies
from .browser_bridge import (
    BrowserBridgeClient, CONF_AUTH_MODE, CONF_BRIDGE_URL, CONF_BRIDGE_TOKEN,
    CONF_BRIDGE_FINGERPRINT, MODE_BROWSER, MODE_COOKIES,
)
from .const import CONF_COOKIES, DOMAIN

_BRIDGE_KEYS = (CONF_BRIDGE_URL, CONF_BRIDGE_TOKEN, CONF_BRIDGE_FINGERPRINT)


def step_schema(mode: str = MODE_COOKIES) -> vol.Schema:
    """Never prefill stored credentials in a form."""
    password = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
    return vol.Schema({
        vol.Optional(CONF_AUTH_MODE, default=mode): vol.In([MODE_COOKIES, MODE_BROWSER]),
        vol.Optional(CONF_COOKIES): password,
        vol.Optional(CONF_BRIDGE_URL): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
        vol.Optional(CONF_BRIDGE_TOKEN): password,
        vol.Optional(CONF_BRIDGE_FINGERPRINT): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
    })


class AmazonMusicConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """The existing entry/unique ID is maintained during reconfiguration."""

    VERSION = 2

    async def _check(self, data: dict[str, Any], existing: config_entries.ConfigEntry | None = None
                     ) -> tuple[dict[str, Any], str | None, str | None]:
        previous = existing.data if existing is not None else {}
        mode = data.get(CONF_AUTH_MODE, previous.get(CONF_AUTH_MODE, MODE_COOKIES))
        session = async_create_clientsession(self.hass, cookie_jar=aiohttp.DummyCookieJar())
        try:
            if mode == MODE_BROWSER:
                supplied = [str(data.get(key) or "").strip() for key in _BRIDGE_KEYS]
                if not any(supplied) and previous.get(CONF_AUTH_MODE) == MODE_BROWSER:
                    supplied = [str(previous.get(key) or "") for key in _BRIDGE_KEYS]
                if not all(supplied):
                    return {}, None, "bridge_config"
                settings = {CONF_AUTH_MODE: MODE_BROWSER, **dict(zip(_BRIDGE_KEYS, supplied))}
                api = BrowserBridgeClient(session, *supplied,
                    expected_customer_id=existing.unique_id if existing is not None else None)
            elif mode == MODE_COOKIES:
                raw = str(data.get(CONF_COOKIES) or "")
                if not raw.strip():
                    return {}, None, "invalid_auth"
                settings = {CONF_COOKIES: clean_cookies(raw)}
                api = AmazonMusicApi(session, settings[CONF_COOKIES],
                    expected_customer_id=existing.unique_id if existing is not None else None)
            else:
                return {}, None, "bridge_config"
            await api.async_refresh_config()
            customer = api.customer_id
            if not customer:
                return {}, None, "invalid_auth"
            if existing is not None and existing.unique_id and customer != existing.unique_id:
                return {}, None, "wrong_account"
            await api.async_list_playlists(1)
            if mode == MODE_COOKIES:
                settings[CONF_COOKIES] = api.cookies
            return settings, customer, None
        except ValueError:
            return {}, None, "bridge_config"
        except AmazonMusicAuthError:
            return {}, None, "invalid_auth"
        except AmazonMusicError:
            return {}, None, "cannot_connect"

    async def async_step_user(self, user_input: dict[str, Any] | None = None
                              ) -> config_entries.ConfigFlowResult:
        errors = {}
        mode = MODE_COOKIES
        if user_input is not None:
            mode = user_input.get(CONF_AUTH_MODE, MODE_COOKIES)
            settings, customer, error = await self._check(user_input)
            if error:
                errors["base"] = error
            else:
                await self.async_set_unique_id(customer)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Amazon Music", data=settings)
        return self.async_show_form(step_id="user", data_schema=step_schema(mode), errors=errors)

    async def _update(self, step_id: str, entry: config_entries.ConfigEntry,
                      user_input: dict[str, Any] | None) -> config_entries.ConfigFlowResult:
        errors = {}
        mode = entry.data.get(CONF_AUTH_MODE, MODE_COOKIES)
        if user_input is not None:
            mode = user_input.get(CONF_AUTH_MODE, mode)
            settings, _, error = await self._check(user_input, entry)
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(entry, data=settings)
        return self.async_show_form(step_id=step_id, data_schema=step_schema(mode), errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> config_entries.ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None
                                       ) -> config_entries.ConfigFlowResult:
        return await self._update("reauth_confirm", self._get_reauth_entry(), user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None
                                     ) -> config_entries.ConfigFlowResult:
        return await self._update("reconfigure", self._get_reconfigure_entry(), user_input)
