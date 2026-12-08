"""Config Auditor: server-verified configuration checks for Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
import homeassistant.helpers.config_validation as cv

from . import frontend as ca_frontend, manual_reports, websocket_api
from .audit import async_run_audit
from .audit_state import AuditState
from .const import (
    CONF_CREATE_REPAIRS,
    CONF_SHOW_PANEL,
    DEFAULT_CREATE_REPAIRS,
    DEFAULT_SHOW_PANEL,
    DOMAIN,
    ISSUE_LEGACY_RESOURCE,
    REPAIR_INTERVAL_HOURS,
)
from .repairs import async_clear_issues, async_sync_issues
from .report_identity import async_report_source

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON)

DATA_WS = f"{DOMAIN}_ws_registered"


@dataclass(slots=True)
class RuntimeData:
    """Per-entry runtime state."""

    audit_state: AuditState = field(default_factory=AuditState)
    card: dict | None = None


type ConfigAuditorConfigEntry = ConfigEntry[RuntimeData]


def _delete_retired_issues(hass: HomeAssistant) -> None:
    # The resource repair of 6.2.1. The card source is now settled
    # automatically, so an open issue is removed after the update.
    ir.async_delete_issue(hass, DOMAIN, ISSUE_LEGACY_RESOURCE)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration (config entry only)."""
    _delete_retired_issues(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> bool:
    """Set up Config Auditor from a config entry."""
    runtime = RuntimeData()
    entry.runtime_data = runtime

    if not hass.data.get(DATA_WS):
        websocket_api.async_register(hass)
        hass.data[DATA_WS] = True

    await ca_frontend.async_register_static(hass)
    # One source of the card (the newer of the integration's copy and a HACS
    # Dashboard download), kept while Home Assistant runs; no repair, no step.
    runtime.card = await ca_frontend.async_register(
        hass, entry.options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL))

    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await ca_frontend.async_unregister(hass, runtime.card)
        raise

    create_repairs = entry.options.get(CONF_CREATE_REPAIRS, DEFAULT_CREATE_REPAIRS)
    if not create_repairs:
        async_clear_issues(hass)

    # The background audit always runs so the audit entities have values right
    # after installation; the Repairs option only decides whether issues are created.
    async def _refresh(_now=None) -> None:
        try:
            async with runtime.audit_state.lock:
                before = await async_report_source(hass, None)
                report = await async_run_audit(hass)
                after = await async_report_source(hass, None)
                if not runtime.audit_state.active or entry.runtime_data is not runtime:
                    return
                same_instance = before.get("instance") and before.get("instance") == after.get("instance")
                if create_repairs and same_instance:
                    async_sync_issues(hass, report)
                runtime.audit_state.publish(report)
                runtime.audit_state.cache_report(report, after.get("instance") if same_instance else None)
        except Exception:  # noqa: BLE001 - background refresh must never crash HA
            _LOGGER.exception("Config Auditor background audit failed")

    entry.async_on_unload(
        async_track_time_interval(hass, _refresh, timedelta(hours=REPAIR_INTERVAL_HOURS))
    )
    if hass.state is CoreState.running:
        entry.async_create_background_task(hass, _refresh(), f"{DOMAIN}_audit")
    else:

        started = False

        @callback
        def _on_started(_event: Event) -> None:
            nonlocal started
            started = True
            entry.async_create_background_task(hass, _refresh(), f"{DOMAIN}_audit")

        remove_started_listener = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_started)

        @callback
        def _remove_pending_started_listener() -> None:
            if not started:
                remove_started_listener()

        entry.async_on_unload(_remove_pending_started_listener)

    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> None:
    """Reload so panel and Repairs options take effect."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> bool:
    """Unload a config entry."""
    runtime: RuntimeData = entry.runtime_data
    runtime.audit_state.active = False
    runtime.audit_state.cache_report(None, None)
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        runtime.audit_state.active = True
        return False
    await ca_frontend.async_unregister(hass, runtime.card)
    runtime.card = None
    if entry.disabled_by is not None:
        # Disabled: hand the card back to the Dashboard download (if any), as on removal.
        await _async_hand_back_card(hass)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> None:
    """Hand the card back, and clean up Repairs issues and stored reports when removed."""
    _delete_retired_issues(hass)
    async_clear_issues(hass)
    await _async_hand_back_card(hass)
    try:
        # Imported manual reports belong to this installation; the copies in
        # each browser stay where they are.
        await manual_reports.async_remove_store(hass)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Config Auditor stored reports could not be removed", exc_info=True)


async def _async_hand_back_card(hass: HomeAssistant) -> None:
    try:
        # With the Dashboard download on disk its resource takes over in place;
        # otherwise the integration's resource goes, since its path is gone after a restart.
        await ca_frontend.async_remove_card_resources(hass)
    except Exception:  # noqa: BLE001 - removal must not fail on a resource error
        _LOGGER.warning("Config Auditor card resource could not be handed back", exc_info=True)
