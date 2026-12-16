"""Config and options flow for Config Auditor."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig

from .const import (
    CONF_CREATE_REPAIRS,
    CONF_SHOW_PANEL,
    DEFAULT_CREATE_REPAIRS,
    DEFAULT_SHOW_PANEL,
    DOMAIN,
    NAME,
)
from .notifications import (
    CONF_NOTIFY,
    CONF_NOTIFY_SERVICES,
    CONF_SEND_TEST,
    LEVELS,
    async_send_test,
    notification_config,
)

# notify.send_message needs a notify entity; persistent_notification is sent anyway.
_NOT_A_PHONE = {"send_message", "persistent_notification"}


def notify_services(hass, saved=()) -> list[str]:
    """notify.<name> services an administrator can choose, plus saved ones that are gone now."""
    try:
        available = set(hass.services.async_services().get("notify", {}))
    except Exception:  # noqa: BLE001 - notify not loaded
        available = set()
    return sorted((available - _NOT_A_PHONE) | set(saved))


def options_from_input(user_input: dict[str, Any], previous: Any) -> dict[str, Any]:
    """Options to store; the test checkbox is an action, never a setting."""
    config = notification_config(previous)
    data = {
        CONF_SHOW_PANEL: bool(user_input.get(CONF_SHOW_PANEL, previous.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL))),
        CONF_CREATE_REPAIRS: bool(user_input.get(
            CONF_CREATE_REPAIRS, previous.get(CONF_CREATE_REPAIRS, DEFAULT_CREATE_REPAIRS))),
    }
    for level in LEVELS:
        data[CONF_NOTIFY[level]] = bool(user_input.get(CONF_NOTIFY[level], config["levels"][level]))
    services = user_input.get(CONF_NOTIFY_SERVICES, config["notify_services"])
    data[CONF_NOTIFY_SERVICES] = notification_config({CONF_NOTIFY_SERVICES: services})["notify_services"]
    return data


class ConfigAuditorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Zero-input, single-instance setup."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Create the entry."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=NAME, data={})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return ConfigAuditorOptionsFlow()


class ConfigAuditorOptionsFlow(OptionsFlow):
    """Sidebar panel, Repairs and notification settings."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        options = self.config_entry.options
        if user_input is not None:
            data = options_from_input(user_input, options)
            if user_input.get(CONF_SEND_TEST):
                await async_send_test(self.hass, notification_config(data))
            return self.async_create_entry(data=data)
        config = notification_config(options)
        schema: dict[Any, Any] = {
            vol.Required(CONF_SHOW_PANEL, default=options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL)): bool,
            vol.Required(
                CONF_CREATE_REPAIRS, default=options.get(CONF_CREATE_REPAIRS, DEFAULT_CREATE_REPAIRS)
            ): bool,
        }
        for level in LEVELS:
            schema[vol.Required(CONF_NOTIFY[level], default=config["levels"][level])] = bool
        choices = notify_services(self.hass, config["notify_services"])
        if choices:
            schema[vol.Optional(CONF_NOTIFY_SERVICES, default=config["notify_services"])] = SelectSelector(
                SelectSelectorConfig(options=choices, multiple=True, custom_value=False))
        schema[vol.Optional(CONF_SEND_TEST, default=False)] = bool
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))
