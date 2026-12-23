"""WebSocket API for Config Auditor."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .audit import async_run_audit
from .const import DOMAIN
from .manual_reports import REPORTS_SCHEMA, STORAGE_KEY, ReportLimitError, ReportStoreClosedError, ReportStoreDamagedError, ReportStoreError, get_store
from .report_identity import async_report_source
from .runner import async_finish_audit, audit_failed

_LOGGER = logging.getLogger(__name__)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the WebSocket commands."""
    websocket_api.async_register_command(hass, ws_audit)
    websocket_api.async_register_command(hass, ws_cached_audit)
    websocket_api.async_register_command(hass, ws_reports_import)
    websocket_api.async_register_command(hass, ws_reports_list)
    websocket_api.async_register_command(hass, ws_reports_clear)


def _loaded(hass: HomeAssistant) -> bool:
    return any(item.state is ConfigEntryState.LOADED for item in hass.config_entries.async_entries(DOMAIN))


def _send_not_loaded(connection: websocket_api.ActiveConnection, msg_id: int) -> None:
    """Translated by the frontend; always sent after the permission check."""
    connection.send_error(msg_id, "not_loaded", "Config Auditor is not loaded",
                          translation_key="not_loaded", translation_domain=DOMAIN)


def _send_storage_error(connection: websocket_api.ActiveConnection, msg_id: int, err: ReportStoreError) -> None:
    if isinstance(err, ReportStoreClosedError):
        _send_not_loaded(connection, msg_id)
        return
    _LOGGER.warning("Config Auditor: stored reports could not be used (%s)", err)
    if isinstance(err, ReportStoreDamagedError):
        connection.send_error(msg_id, "storage_damaged", "The reports file was damaged and is set aside",
                              translation_key="storage_damaged", translation_domain=DOMAIN)
        return
    connection.send_error(msg_id, "storage_error", "The reports file could not be read or written",
                          translation_key="storage_error", translation_domain=DOMAIN)


def _report_user(connection: websocket_api.ActiveConnection) -> str | None:
    user = connection.user
    user_id = getattr(user, "id", None)
    if not getattr(user, "is_admin", False) or not getattr(user, "is_active", True) or not isinstance(user_id, str) or not user_id:
        return None
    return user_id


# Manual reports: per user and card scope (storage_key), administrators only,
# like the card's own reports view. The report schema is validated before the
# handler runs; anything else is rejected with invalid_format.
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/reports/import",
    vol.Required("storage_key"): STORAGE_KEY,
    vol.Required("reports"): REPORTS_SCHEMA,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reports_import(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Store reports from the browser; a repeat import adds no duplicates."""
    if (user_id := _report_user(connection)) is None:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not _loaded(hass):
        _send_not_loaded(connection, msg["id"])
        return
    try:
        result = await get_store(hass).async_import(user_id, msg["storage_key"], msg["reports"])
    except ReportLimitError:
        connection.send_error(msg["id"], "limit_reached", "Too many card scopes with stored reports",
                              translation_key="limit_reached", translation_domain=DOMAIN)
        return
    except ReportStoreError as err:
        _send_storage_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/reports/list",
    vol.Required("storage_key"): STORAGE_KEY,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reports_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the stored reports of this user for one card scope."""
    if (user_id := _report_user(connection)) is None:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not _loaded(hass):
        _send_not_loaded(connection, msg["id"])
        return
    try:
        reports = await get_store(hass).async_list(user_id, msg["storage_key"])
    except ReportStoreError as err:
        _send_storage_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"reports": reports})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/reports/clear",
    vol.Required("storage_key"): STORAGE_KEY,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reports_clear(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete the stored reports of this user for one card scope."""
    if (user_id := _report_user(connection)) is None:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not _loaded(hass):
        _send_not_loaded(connection, msg["id"])
        return
    try:
        removed = await get_store(hass).async_clear(user_id, msg["storage_key"])
    except ReportStoreError as err:
        _send_storage_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"removed": removed})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/audit/cached"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cached_audit(hass, connection, msg):
    """Read the most recent server audit without starting a scan."""
    entry = next((item for item in hass.config_entries.async_entries(DOMAIN)
                  if item.state is ConfigEntryState.LOADED), None)
    runtime = getattr(entry, "runtime_data", None)
    if (user_id := _report_user(connection)) is None:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if entry is None or runtime is None:
        _send_not_loaded(connection, msg["id"])
        return
    source = await async_report_source(hass, user_id)
    if _report_user(connection) != user_id:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if entry.state is not ConfigEntryState.LOADED or getattr(entry, "runtime_data", None) is not runtime:
        _send_not_loaded(connection, msg["id"])
        return
    state = runtime.audit_state
    report = state.cached_report(source.get("instance") if source.get("confirmed") else None)
    connection.send_result(msg["id"], {**report, "report_source": source} if report is not None else None)


@asynccontextmanager
async def _unlocked():
    yield


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/audit"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_audit(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Run one manual scan at a time for this integration."""
    entry = next((item for item in hass.config_entries.async_entries(DOMAIN)
                  if item.state is ConfigEntryState.LOADED), None)
    # Kept here: Home Assistant drops entry.runtime_data when the entry is unloaded.
    runtime = getattr(entry, "runtime_data", None)
    state = getattr(runtime, "audit_state", None)
    async with getattr(state, "lock", _unlocked()):
        try:
            await _ws_audit_locked(hass, connection, msg)
        except Exception as err:  # noqa: BLE001 - the same answer as the run_audit action
            if entry is None or entry.state is not ConfigEntryState.LOADED or getattr(entry, "runtime_data", None) is not runtime:
                # Disabled, reloaded or removed while the audit ran: nothing to count.
                _LOGGER.debug("Config Auditor audit stopped with the integration", exc_info=True)
                _send_not_loaded(connection, msg["id"])
                return
            _LOGGER.exception("Config Auditor audit failed")
            audit_failed(hass, runtime, err)
            connection.send_error(msg["id"], "audit_failed", "The audit could not run",
                                  translation_key="audit_failed", translation_domain=DOMAIN)


async def _ws_audit_locked(hass, connection, msg):
    entry = next((item for item in hass.config_entries.async_entries(DOMAIN)
                  if item.state is ConfigEntryState.LOADED), None)
    runtime = getattr(entry, "runtime_data", None)

    def is_loaded() -> bool:
        return (entry is not None and entry.state is ConfigEntryState.LOADED
                and getattr(entry, "runtime_data", None) is runtime
                and any(item is entry for item in hass.config_entries.async_entries(DOMAIN)))

    if not is_loaded():
        _send_not_loaded(connection, msg["id"])
        return
    audit_user_id = getattr(connection.user, "id", None)
    source_before = await async_report_source(hass, audit_user_id)
    if not connection.user.is_admin or getattr(connection.user, "id", None) != audit_user_id:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not is_loaded():
        _send_not_loaded(connection, msg["id"])
        return
    report = await async_run_audit(hass)
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not is_loaded():
        _send_not_loaded(connection, msg["id"])
        return
    source = await async_report_source(hass, audit_user_id)
    if not connection.user.is_admin or getattr(connection.user, "id", None) != audit_user_id:
        connection.send_error(msg["id"], "unauthorized", "Administrator permissions are required")
        return
    if not is_loaded():
        _send_not_loaded(connection, msg["id"])
        return
    if not source_before.get("confirmed") or source_before != source:
        source = {**source, "instance": None, "confirmed": False}
    if getattr(runtime, "audit_state", None) is not None:
        await async_finish_audit(hass, entry, runtime, report,
                                 source.get("instance") if source.get("confirmed") else None)
    connection.send_result(msg["id"], {**report, "report_source": source})
