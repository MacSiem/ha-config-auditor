"""WebSocket API for Config Auditor."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .audit import async_run_audit
from .const import DOMAIN
from .report_identity import async_report_source


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the WebSocket commands."""
    websocket_api.async_register_command(hass, ws_audit)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/audit"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_audit(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Run the server-side checks and return the findings."""
    entry = next((item for item in hass.config_entries.async_entries(DOMAIN)
                  if item.state is ConfigEntryState.LOADED), None)
    runtime = getattr(entry, "runtime_data", None)

    def is_loaded() -> bool:
        return (entry is not None and entry.state is ConfigEntryState.LOADED
                and getattr(entry, "runtime_data", None) is runtime
                and any(item is entry for item in hass.config_entries.async_entries(DOMAIN)))

    if not is_loaded():
        connection.send_error(msg["id"], "unavailable", "Config Auditor integration is not loaded")
        return
    audit_user_id = getattr(connection.user, "id", None)
    source_before = await async_report_source(hass, audit_user_id)
    if not connection.user.is_admin or getattr(connection.user, "id", None) != audit_user_id:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not is_loaded():
        connection.send_error(msg["id"], "unavailable", "Config Auditor integration was unloaded")
        return
    report = await async_run_audit(hass)
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not is_loaded():
        connection.send_error(msg["id"], "unavailable", "Config Auditor integration was unloaded")
        return
    source = await async_report_source(hass, audit_user_id)
    if not connection.user.is_admin or getattr(connection.user, "id", None) != audit_user_id:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not is_loaded():
        connection.send_error(msg["id"], "unavailable", "Config Auditor integration was unloaded")
        return
    if not source_before.get("confirmed") or source_before != source:
        source = {**source, "instance": None, "confirmed": False}
    state = getattr(runtime, "audit_state", None)
    if state is not None:
        state.publish(report)
    connection.send_result(msg["id"], {**report, "report_source": source})
