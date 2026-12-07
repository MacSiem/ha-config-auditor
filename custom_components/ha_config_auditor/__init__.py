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

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON)

DATA_WS = f"{DOMAIN}_ws_registered"


@dataclass(slots=True)
class RuntimeData:
    """Per-entry runtime state."""

    audit_state: AuditState = field(default_factory=AuditState)
    panel_registered: bool = False
    card_registration: str | None = None


type ConfigAuditorConfigEntry = ConfigEntry[RuntimeData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration (config entry only)."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> bool:
    """Set up Config Auditor from a config entry."""
    runtime = RuntimeData()
    entry.runtime_data = runtime

    if not hass.data.get(DATA_WS):
        websocket_api.async_register(hass)
        hass.data[DATA_WS] = True

    await ca_frontend.async_register_static(hass)
    runtime.card_registration = await ca_frontend.async_register_card(hass)
    if runtime.card_registration == "migration_required":
        # A HACS Dashboard (or other) copy of the card is still a resource; the
        # repair switches it to the integration's copy without a gap.
        ir.async_create_issue(
            hass, DOMAIN, ISSUE_LEGACY_RESOURCE, is_fixable=True,
            severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_LEGACY_RESOURCE,
        )
    elif runtime.card_registration != "extra_js_url":
        ir.async_delete_issue(hass, DOMAIN, ISSUE_LEGACY_RESOURCE)
    if entry.options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL):
        runtime.panel_registered = await ca_frontend.async_register_panel(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    create_repairs = entry.options.get(CONF_CREATE_REPAIRS, DEFAULT_CREATE_REPAIRS)
    if not create_repairs:
        async_clear_issues(hass)

    # The background audit always runs so the audit entities have values right
    # after installation; the Repairs option only decides whether issues are created.
    async def _refresh(_now=None) -> None:
        try:
            report = await async_run_audit(hass)
            if create_repairs:
                async_sync_issues(hass, report)
            entry.runtime_data.audit_state.publish(report)
        except Exception:  # noqa: BLE001 - background refresh must never crash HA
            _LOGGER.exception("Config Auditor background audit failed")

    entry.async_on_unload(
        async_track_time_interval(hass, _refresh, timedelta(hours=REPAIR_INTERVAL_HOURS))
    )
    if hass.state is CoreState.running:
        entry.async_create_background_task(hass, _refresh(), f"{DOMAIN}_audit")
    else:

        @callback
        def _on_started(_event: Event) -> None:
            entry.async_create_background_task(hass, _refresh(), f"{DOMAIN}_audit")

        entry.async_on_unload(
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_started)
        )

    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> None:
    """Reload so panel and Repairs options take effect."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> bool:
    """Unload a config entry."""
    runtime: RuntimeData = entry.runtime_data
    runtime.audit_state.active = False
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        runtime.audit_state.active = True
        return False
    if runtime.panel_registered:
        ca_frontend.async_unregister_panel(hass)
        runtime.panel_registered = False
    if runtime.card_registration == "extra_js_url":
        ca_frontend.async_unregister_extra_card(hass)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> None:
    """Clean up the Lovelace resources, Repairs issues and stored reports when removed."""
    ir.async_delete_issue(hass, DOMAIN, ISSUE_LEGACY_RESOURCE)
    async_clear_issues(hass)
    await ca_frontend.async_unregister_card(hass)
    try:
        # Its static path is gone after the next restart, so a resource on it
        # (for example the one the repair switched) would only show an error.
        await ca_frontend.async_remove_card_resources(hass)
    except Exception:  # noqa: BLE001 - removal must not fail on a resource error
        _LOGGER.warning("Config Auditor resource could not be removed with the integration", exc_info=True)
    try:
        # Imported manual reports belong to this installation; the copies in
        # each browser stay where they are.
        await manual_reports.async_remove_store(hass)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Config Auditor stored reports could not be removed", exc_info=True)
