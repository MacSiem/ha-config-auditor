"""Config Auditor: server-verified configuration checks for Home Assistant."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import timedelta
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, Event, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized, UnknownUser
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
import homeassistant.helpers.config_validation as cv

from . import frontend as ca_frontend, manual_reports, notifications, recovery, runner, websocket_api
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
from .repairs import async_clear_issues
from .report_identity import async_report_source

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON)

SERVICE_RUN_AUDIT = "run_audit"
SERVICE_TEST_NOTIFICATION = "send_test_notification"


@dataclass(slots=True)
class RuntimeData:
    """Per-entry runtime state."""

    audit_state: AuditState = field(default_factory=AuditState)
    card: dict | None = None
    notifier: Any = None
    # The audit started by the schedule or the run_audit action; a second
    # request while it runs waits for the same result instead of a new run.
    audit_task: asyncio.Task | None = None
    generation: int = 0
    failures: int = 0
    last_summary: dict | None = None


type ConfigAuditorConfigEntry = ConfigEntry[RuntimeData]


def _delete_retired_issues(hass: HomeAssistant) -> None:
    # The resource repair of 6.2.1. The card source is now settled
    # automatically, so an open issue is removed after the update.
    ir.async_delete_issue(hass, DOMAIN, ISSUE_LEGACY_RESOURCE)


@callback
def _async_withdraw(hass: HomeAssistant) -> None:
    """Disabled or removed: nothing is checked any more, so nothing stays on screen."""
    async_clear_issues(hass)
    ir.async_delete_issue(hass, DOMAIN, runner.ISSUE_AUDIT_FAILED)
    for level in notifications.LEVELS:
        notifications.dismiss(hass, level)


def _recoverable_stores(hass: HomeAssistant) -> dict:
    return {
        "manual_reports": manual_reports.get_store(hass).store,
        "notifications": notifications.notification_store(hass),
    }


async def _admin_or_none(hass: HomeAssistant, call: ServiceCall):
    """Return the calling administrator, or None for automations and scripts.

    Home Assistant 2025.2 (the minimum version) has no ``supports_response`` in
    ``async_register_admin_service``, so actions that return a response check
    the user here, the same way that helper does.
    """
    if not call.context.user_id:
        return None
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context)
    if not user.is_active or not user.is_admin:
        raise Unauthorized(context=call.context)
    return user


def _loaded_entry(hass: HomeAssistant):
    return next((item for item in hass.config_entries.async_entries(DOMAIN)
                 if item.state is ConfigEntryState.LOADED
                 and getattr(item, "runtime_data", None) is not None), None)


async def async_shared_audit(hass: HomeAssistant, entry: ConfigEntry, runtime: RuntimeData) -> dict | None:
    """Run one audit, or join the one already running; returns its summary.

    None means the entry was unloaded while the audit ran (nothing published).
    """
    task = runtime.audit_task
    if task is None or task.done():
        joined = runtime.audit_state.lock.locked()
        generation = runtime.generation
        task = runtime.audit_task = hass.async_create_task(
            _async_audit_once(hass, entry, runtime, generation if joined else None), f"{DOMAIN}_audit_run")
    return await asyncio.shield(task)


async def _async_audit_once(hass, entry, runtime, joined_generation):
    async with runtime.audit_state.lock:
        if joined_generation is not None and runtime.generation > joined_generation and runtime.last_summary:
            # An audit from the panel or the button finished while we waited: use it.
            return dict(runtime.last_summary)
        try:
            before = await async_report_source(hass, None)
            report = await async_run_audit(hass)
            after = await async_report_source(hass, None)
        except Exception as err:
            if not runtime.audit_state.active:
                return None  # disabled or reloaded while the audit ran
            runner.audit_failed(hass, runtime, err)
            raise
        if not runtime.audit_state.active or getattr(entry, "runtime_data", None) is not runtime:
            return None
        same_instance = before.get("instance") and before.get("instance") == after.get("instance")
        return await runner.async_finish_audit(
            hass, entry, runtime, report, after.get("instance") if same_instance else None)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration (config entry only).

    Actions and WebSocket commands are registered here, so they exist without a
    loaded entry and answer ``not_loaded`` after checking permissions.
    """
    _delete_retired_issues(hass)
    websocket_api.async_register(hass)
    # Also here: after a restart with a failing entry the card still loads and says why.
    try:
        await ca_frontend.async_register_static(hass)
    except Exception:  # noqa: BLE001 - setup of the entry tries again
        _LOGGER.warning("Config Auditor card files could not be served yet", exc_info=True)

    @callback
    def _entry_changed(_change, entry: ConfigEntry) -> None:
        # Not in async_unload_entry: Home Assistant does not call it for an
        # entry that failed to load after an earlier run had shown something.
        if entry.domain == DOMAIN and entry.disabled_by is not None:
            _async_withdraw(hass)

    async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _entry_changed)

    async def run_audit(call: ServiceCall):
        # Automations and scripts run without a user; people must be administrators.
        await _admin_or_none(hass, call)
        entry = _loaded_entry(hass)
        if entry is None:
            raise ServiceValidationError(
                "Config Auditor is not loaded", translation_domain=DOMAIN, translation_key="not_loaded")
        try:
            result = await async_shared_audit(hass, entry, entry.runtime_data)
        except Exception as err:
            raise HomeAssistantError(
                "The audit could not run", translation_domain=DOMAIN, translation_key="audit_failed") from err
        if result is None:
            raise ServiceValidationError(
                "Config Auditor is not loaded", translation_domain=DOMAIN, translation_key="not_loaded")
        return result if call.return_response else None

    hass.services.async_register(DOMAIN, SERVICE_RUN_AUDIT, run_audit, schema=vol.Schema({}),
                                 supports_response=SupportsResponse.OPTIONAL)

    async def send_test(call: ServiceCall):
        # Automations and scripts run without a user; people must be administrators.
        user = await _admin_or_none(hass, call)
        entry = _loaded_entry(hass)
        if entry is None:
            raise ServiceValidationError(
                "Config Auditor is not loaded", translation_domain=DOMAIN, translation_key="not_loaded")
        result = await notifications.async_send_test(hass, entry.runtime_data.notifier.config)
        if not call.return_response:
            return None
        if user is None:
            # Automations and scripts get status and counts, not the names of notify services.
            return {"status": "sent" if not result["skipped"] else "partial",
                    "delivered": len(result["delivered"]), "skipped": len(result["skipped"])}
        return result

    hass.services.async_register(DOMAIN, SERVICE_TEST_NOTIFICATION, send_test, schema=vol.Schema({}),
                                 supports_response=SupportsResponse.OPTIONAL)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> bool:
    """Set up Config Auditor from a config entry."""
    # 6.2.6: settings, reports and notification memory kept from a removed entry.
    recovered = await recovery.async_restore(hass, _recoverable_stores(hass))
    if recovered and not entry.options:
        hass.config_entries.async_update_entry(entry, options=recovered)

    runtime = RuntimeData()
    runtime.notifier = notifications.ProblemNotifier(
        hass, entry.options, panel=entry.options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL))
    await runtime.notifier.async_load()
    entry.runtime_data = runtime
    try:
        runtime.notifier.async_listen()
        await _async_setup_steps(hass, entry, runtime)
    except BaseException:
        await _async_undo_setup(hass, entry, runtime)
        raise
    return True


async def _async_undo_setup(hass: HomeAssistant, entry: ConfigEntry, runtime: RuntimeData) -> None:
    """Undo what a failed setup created; earlier resources, settings and reports stay.

    The static path cannot be removed; its flag stays so a retry does not
    register it twice.
    """
    runtime.audit_state.active = False
    await runtime.notifier.async_stop()
    # One by one: some platforms may never have been set up.
    for platform in PLATFORMS:
        try:
            await hass.config_entries.async_unload_platforms(entry, (platform,))
        except ValueError:  # "Config entry was never loaded"
            _LOGGER.debug("Config Auditor platform %s was not loaded", platform)
        except Exception:  # noqa: BLE001 - the setup error is the one to report
            _LOGGER.warning("Config Auditor cleanup after a failed setup was incomplete", exc_info=True)
    try:
        await ca_frontend.async_discard(hass, runtime.card)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Config Auditor cleanup after a failed setup was incomplete", exc_info=True)
    runtime.card = None


async def _async_setup_steps(hass: HomeAssistant, entry: ConfigEntry, runtime: RuntimeData) -> None:
    await ca_frontend.async_register_static(hass)
    # One source of the card (the newer of the integration's copy and a HACS
    # Dashboard download), kept while Home Assistant runs; no repair, no step.
    runtime.card = await ca_frontend.async_register(
        hass, entry.options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    create_repairs = entry.options.get(CONF_CREATE_REPAIRS, DEFAULT_CREATE_REPAIRS)
    if not create_repairs:
        async_clear_issues(hass)

    # The background audit always runs so the audit entities have values right
    # after installation; the Repairs option only decides whether issues are created.
    async def _refresh(_now=None) -> None:
        try:
            await async_shared_audit(hass, entry, runtime)
        except Exception:  # noqa: BLE001 - background refresh must never crash HA
            _LOGGER.exception("Config Auditor background audit failed")

    # Subscribed last: after a failed setup Home Assistant 2025.2 does not run
    # ``async_on_unload`` callbacks, so nothing below may be able to fail.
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
    await runtime.notifier.async_stop()
    await ca_frontend.async_unregister(hass, runtime.card)
    runtime.card = None
    if entry.disabled_by is not None:
        # Disabled: hand the card back to the Dashboard download (if any), as on removal.
        await _async_hand_back_card(hass)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigAuditorConfigEntry) -> None:
    """Hand the card back and clean up Repairs issues and notifications when removed.

    Options, stored reports and notification memory are kept in a recovery
    copy, so adding Config Auditor again restores them.
    """
    _delete_retired_issues(hass)
    _async_withdraw(hass)
    ir.async_delete_issue(hass, DOMAIN, recovery.ISSUE_UNREADABLE)
    await _async_hand_back_card(hass)
    try:
        # Reports that are being saved now are finished first and so are in the copy.
        async with manual_reports.get_store(hass).async_closing():
            await recovery.async_keep(hass, entry.options, _recoverable_stores(hass))
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Config Auditor settings could not be kept for a later setup", exc_info=True)
    manual_reports.forget_store(hass)


async def _async_hand_back_card(hass: HomeAssistant) -> None:
    try:
        # With the Dashboard download on disk its resource takes over in place;
        # otherwise the integration's resource goes, since its path is gone after a restart.
        await ca_frontend.async_remove_card_resources(hass)
    except Exception:  # noqa: BLE001 - removal must not fail on a resource error
        _LOGGER.warning("Config Auditor card resource could not be handed back", exc_info=True)
