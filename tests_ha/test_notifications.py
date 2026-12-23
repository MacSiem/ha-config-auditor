"""6.2.6: run_audit action, notifications, Repairs for a failing audit, remove → add."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest
from homeassistant.components.persistent_notification import _async_get_or_create_notifications
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, Unauthorized, UnknownUser
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from custom_components.ha_config_auditor import notifications
from custom_components.ha_config_auditor.const import CONF_CREATE_REPAIRS, CONF_SHOW_PANEL, DOMAIN
from custom_components.ha_config_auditor.manual_reports import STORE_KEY as REPORTS_KEY
from custom_components.ha_config_auditor.recovery import STORE_KEY as RECOVERY_KEY
from custom_components.ha_config_auditor.repairs import KNOWN_FINDINGS
from tests_ha.test_integration import _setup
from tests_ha.test_manual_reports import _call, _report

ERRORS_ID = notifications.NOTIFICATION_ID["fail"]
WARNINGS_ID = notifications.NOTIFICATION_ID["warning"]


def _findings(*items):
    return {
        "generated_at": "2026-12-16T08:00:00+00:00",
        "findings": [{"id": i, "status": s, "title": f"Title {i}", "detail": "d", "fix": None} for i, s in items],
    }


class FakeAudit:
    """A controllable audit: the next report, a call counter and an optional gate."""

    def __init__(self, report):
        self.report = report
        self.calls = 0
        self.gate: asyncio.Event | None = None
        self.error: Exception | None = None

    async def __call__(self, _hass):
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return self.report


@pytest.fixture
def audit(monkeypatch):
    fake = FakeAudit(_findings(("http_transport", "fail"), ("auth_admin_mfa", "warning"), ("http_ip_ban", "pass")))

    async def source(_hass, _user):
        return {"instance": "synthetic-instance"}

    monkeypatch.setattr("custom_components.ha_config_auditor.async_run_audit", fake)
    monkeypatch.setattr("custom_components.ha_config_auditor.async_report_source", source)
    return fake


def _notes(hass):
    return _async_get_or_create_notifications(hass)


async def _run(hass, **kwargs):
    return await hass.services.async_call(DOMAIN, "run_audit", {}, blocking=True, **kwargs)


# --- A4: run_audit action -------------------------------------------------

async def test_run_audit_service_returns_summary(hass: HomeAssistant, audit) -> None:
    await _setup(hass)
    assert hass.services.has_service(DOMAIN, "run_audit")
    calls = audit.calls
    result = await _run(hass, return_response=True)
    assert audit.calls == calls + 1
    assert result["counts"] == {"fail": 1, "warning": 1, "skipped": 0, "pass": 1, "info": 0}
    assert result["generated_at"] == "2026-12-16T08:00:00+00:00"
    assert isinstance(result["finished_at"], str) and result["finished_at"].endswith("+00:00")
    # Without a response the action still runs (automations, scripts).
    assert await _run(hass) is None
    assert audit.calls == calls + 2
    assert hass.states.get("sensor.config_auditor_errors").state == "1"


async def test_run_audit_service_is_admin_only(hass: HomeAssistant, audit, hass_read_only_user) -> None:
    await _setup(hass)
    before = audit.calls
    with pytest.raises(Unauthorized):
        await _run(hass, context=Context(user_id=hass_read_only_user.id))
    with pytest.raises(UnknownUser):
        await _run(hass, context=Context(user_id="no-such-user"))
    assert audit.calls == before


async def test_run_audit_service_allows_admins_and_automations(
        hass: HomeAssistant, audit, hass_admin_user) -> None:
    await _setup(hass)
    by_admin = await _run(hass, context=Context(user_id=hass_admin_user.id), return_response=True)
    assert by_admin["counts"]["fail"] == 1
    # Automations and scripts call without a user.
    by_automation = await _run(hass, context=Context(), return_response=True)
    assert by_automation["counts"]["fail"] == 1


async def test_send_test_notification_service_is_admin_only(
        hass: HomeAssistant, audit, hass_admin_user, hass_read_only_user) -> None:
    await _setup(hass)
    for user_id, error in ((hass_read_only_user.id, Unauthorized), ("no-such-user", UnknownUser)):
        with pytest.raises(error):
            await hass.services.async_call(DOMAIN, "send_test_notification", {}, blocking=True,
                                           context=Context(user_id=user_id))
    assert notifications.TEST_NOTIFICATION_ID not in _notes(hass)
    result = await hass.services.async_call(DOMAIN, "send_test_notification", {}, blocking=True,
                                            context=Context(user_id=hass_admin_user.id), return_response=True)
    assert result == {"delivered": ["persistent_notification"], "skipped": []}


async def test_concurrent_calls_join_the_running_audit(hass: HomeAssistant, audit) -> None:
    await _setup(hass)
    calls = audit.calls
    audit.gate = asyncio.Event()
    first = hass.async_create_task(_run(hass, return_response=True))
    second = hass.async_create_task(_run(hass, return_response=True))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    audit.gate.set()
    one, two = await asyncio.gather(first, second)
    assert audit.calls == calls + 1
    assert one == two


async def test_run_audit_without_loaded_entry_raises(hass: HomeAssistant, audit) -> None:
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(HomeAssistantError):
        await _run(hass)


# --- V1: notifications ----------------------------------------------------

async def test_new_error_notifies_once_and_is_dismissed_when_fixed(hass: HomeAssistant, audit, hass_storage) -> None:
    hass.config.language = "pl"
    entry = await _setup(hass)
    note = _notes(hass)[ERRORS_ID]
    assert "nowe błędy" in note["title"] and "- Zewnętrzny adres URL używa zwykłego HTTP" in note["message"]
    assert WARNINGS_ID not in _notes(hass)  # warnings are off by default
    assert hass_storage[notifications.STORE_KEY]["data"]["announced"]["fail"] == ["http_transport"]

    # The same error again: nothing new is sent (the user dismissed it).
    _notes(hass).pop(ERRORS_ID)
    await _run(hass)
    assert ERRORS_ID not in _notes(hass)

    # A restart (reload) does not repeat it either.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ERRORS_ID not in _notes(hass)

    # A second error appears: one notification, listing only the new one.
    audit.report = _findings(("http_transport", "fail"), ("auth_providers", "fail"))
    await _run(hass)
    note = _notes(hass)[ERRORS_ID]
    assert "Title auth_providers" in note["message"] and "zwykłego HTTP" not in note["message"]

    # All fixed: the notification goes away by itself.
    audit.report = _findings(("http_transport", "pass"), ("auth_providers", "pass"))
    await _run(hass)
    assert ERRORS_ID not in _notes(hass)
    assert hass_storage[notifications.STORE_KEY]["data"]["announced"]["fail"] == []


def _phone(hass):
    sent = []

    async def phone(call: ServiceCall) -> None:
        sent.append(call.data)

    hass.services.async_register("notify", "mobile_app_phone", phone)
    return sent


THREE_ERRORS = (("http_transport", "fail"), ("auth_providers", "fail"), ("http_ip_ban", "fail"))


async def test_fewer_errors_rewrite_the_notification_quietly(hass: HomeAssistant, audit) -> None:
    sent = _phone(hass)
    audit.report = _findings(*THREE_ERRORS)
    await _setup(hass, {"notify_services": ["mobile_app_phone"]})
    assert _notes(hass)[ERRORS_ID]["title"] == "Config Auditor: 3 new configuration errors" and len(sent) == 1
    audit.report = _findings(("http_transport", "fail"), ("auth_providers", "fail"), ("http_ip_ban", "pass"))
    await _run(hass)
    note = _notes(hass)[ERRORS_ID]
    assert note["title"] == "Config Auditor: 2 configuration errors"
    assert "Title auth_providers" in note["message"] and "Title http_transport" in note["message"]
    assert "Title http_ip_ban" not in note["message"]
    assert len(sent) == 1, "fewer errors are not sent to phones"
    # The same errors again: the notification is not written again.
    created = note["created_at"]
    await _run(hass)
    assert _notes(hass)[ERRORS_ID]["created_at"] == created and len(sent) == 1
    # A notification the user dismissed is not shown again when the list shrinks.
    _notes(hass).pop(ERRORS_ID)
    audit.report = _findings(("http_transport", "fail"), ("auth_providers", "pass"), ("http_ip_ban", "pass"))
    await _run(hass)
    assert ERRORS_ID not in _notes(hass) and len(sent) == 1


async def test_a_reload_corrects_the_notification_shown_before(hass: HomeAssistant, audit) -> None:
    sent = _phone(hass)
    audit.report = _findings(*THREE_ERRORS)
    entry = await _setup(hass, {"notify_services": ["mobile_app_phone"]})
    announced = dict(_notes(hass)[ERRORS_ID])
    # The same errors after a reload: nothing sent, the notification is unchanged.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _notes(hass)[ERRORS_ID] == announced and len(sent) == 1
    # Fixed while the integration reloads: the new run corrects the old notification.
    audit.report = _findings(("http_transport", "fail"), ("auth_providers", "fail"), ("http_ip_ban", "pass"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _notes(hass)[ERRORS_ID]["title"] == "Config Auditor: 2 configuration errors" and len(sent) == 1
    # Nothing left after a reload: the notification is removed.
    audit.report = _findings(("http_transport", "pass"), ("auth_providers", "pass"), ("http_ip_ban", "pass"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ERRORS_ID not in _notes(hass) and len(sent) == 1


async def test_fewer_warnings_in_polish(hass: HomeAssistant, audit) -> None:
    hass.config.language = "pl"
    audit.report = _findings(("auth_admin_mfa", "warning"), ("http_ip_ban", "warning"))
    await _setup(hass, {"notify_warnings": True})
    audit.report = _findings(("auth_admin_mfa", "warning"), ("http_ip_ban", "pass"))
    await _run(hass)
    note = _notes(hass)[WARNINGS_ID]
    assert note["title"] == "Config Auditor: ostrzeżenia (1)"
    assert "Ostrzeżenia, które nadal trwają: 1." in note["message"] and "- Administratorzy bez uwierzytelniania dwuskładnikowego" in note["message"]


async def test_check_that_could_not_run_does_not_resolve(hass: HomeAssistant, audit) -> None:
    await _setup(hass)
    assert ERRORS_ID in _notes(hass)
    audit.report = _findings(("http_transport", "skipped"))
    await _run(hass)
    assert ERRORS_ID in _notes(hass)


async def test_warnings_and_phones_when_enabled(hass: HomeAssistant, audit, caplog) -> None:
    sent = []

    async def phone(call: ServiceCall) -> None:
        sent.append(call.data)

    async def broken(call: ServiceCall) -> None:
        raise HomeAssistantError("offline")

    hass.services.async_register("notify", "mobile_app_phone", phone)
    hass.services.async_register("notify", "mobile_app_broken", broken)
    caplog.set_level(logging.WARNING)
    await _setup(hass, {"notify_warnings": True,
                        "notify_services": ["mobile_app_broken", "mobile_app_gone", "mobile_app_phone"]})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ERRORS_ID in _notes(hass) and WARNINGS_ID in _notes(hass)
    assert len(sent) == 2 and {item["title"] for item in sent} == {
        _notes(hass)[ERRORS_ID]["title"], _notes(hass)[WARNINGS_ID]["title"]}
    assert "notify.mobile_app_gone is not available" in caplog.text
    assert "could not send to notify.mobile_app_broken" in caplog.text


async def test_errors_off_sends_nothing(hass: HomeAssistant, audit) -> None:
    await _setup(hass, {"notify_errors": False})
    assert ERRORS_ID not in _notes(hass)


async def test_options_flow_defaults_save_and_test_notification(hass: HomeAssistant, audit) -> None:
    async def phone(call: ServiceCall) -> None:
        sent.append(call.data)

    sent = []
    hass.services.async_register("notify", "mobile_app_phone", phone)
    entry = await _setup(hass)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["type"] is FlowResultType.FORM
    defaults = {str(key): key.default() for key in flow["data_schema"].schema if hasattr(key, "default")}
    assert defaults["notify_errors"] is True and defaults["notify_warnings"] is False
    assert defaults["send_test_notification"] is False
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {
        CONF_SHOW_PANEL: True, CONF_CREATE_REPAIRS: False, "notify_errors": True, "notify_warnings": True,
        "notify_services": ["mobile_app_phone"], "send_test_notification": True})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "send_test_notification" not in entry.options
    assert entry.options["notify_services"] == ["mobile_app_phone"] and entry.options["notify_warnings"] is True
    assert notifications.TEST_NOTIFICATION_ID in _notes(hass)
    assert any(item["title"] == "Config Auditor: test notification" for item in sent)


async def test_send_test_notification_service(hass: HomeAssistant, audit) -> None:
    await _setup(hass)
    result = await hass.services.async_call(DOMAIN, "send_test_notification", {}, blocking=True,
                                            return_response=True)
    # Without a user: status and counts only, no service names.
    assert result == {"status": "sent", "delivered": 1, "skipped": 0}


async def test_damaged_notification_memory_starts_empty(hass: HomeAssistant, audit, hass_storage) -> None:
    hass_storage[notifications.STORE_KEY] = {"version": 1, "minor_version": 1, "key": notifications.STORE_KEY,
                                              "data": {"version": 1, "announced": {"fail": "oops"}}}
    await _setup(hass)
    assert ERRORS_ID in _notes(hass)


# --- V2: Repairs ----------------------------------------------------------

async def test_repeatedly_failing_audit_creates_and_clears_a_repair(hass: HomeAssistant, audit) -> None:
    await _setup(hass)
    registry = ir.async_get(hass)
    audit.error = OSError("disk")
    for _ in range(3):
        with pytest.raises(HomeAssistantError):
            await _run(hass)
    issue = registry.async_get_issue(DOMAIN, "audit_failed")
    assert issue is not None and issue.translation_placeholders == {"count": "3", "error": "OSError"}
    audit.error = None
    await _run(hass)
    assert registry.async_get_issue(DOMAIN, "audit_failed") is None


async def test_unknown_finding_uses_the_general_text_without_details(hass: HomeAssistant, audit) -> None:
    audit.report = {"generated_at": "2026-12-16T08:00:00+00:00", "findings": [
        {"id": "a", "status": "fail", "title": "A", "detail": "secret detail", "fix": "Do this"}]}
    await _setup(hass, {CONF_CREATE_REPAIRS: True})
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "finding_a")
    assert issue.translation_key == "finding_generic"
    assert not issue.translation_placeholders


async def test_notifications_carry_titles_not_details(hass: HomeAssistant, audit) -> None:
    """Persistent notifications are visible to every user: counts and titles only."""
    audit.report = {"generated_at": "2026-12-16T08:00:00+00:00", "findings": [
        {"id": "auth_admin_mfa", "status": "warning", "title": "1 administrator without two-factor authentication",
         "detail": "Administrators without MFA: Zażółć Admin.", "fix": "f", "evidence": {"without_mfa": ["Zażółć Admin"]}},
        {"id": "yaml_plaintext_secrets", "status": "warning", "title": "2 secret-looking values written directly in YAML",
         "detail": "Found in packages/cam.yaml:12 (rtsp_key).", "fix": "f", "evidence": {"total": 2}},
        {"id": "http_trusted_proxies", "status": "fail", "title": "Every address is trusted as a proxy",
         "detail": "trusted_proxies contains 0.0.0.0/0, so any client", "fix": "f"}]}
    await _setup(hass, {"notify_warnings": True})
    text = repr({key: (item["title"], item["message"]) for key, item in _notes(hass).items()})
    assert ERRORS_ID in _notes(hass) and WARNINGS_ID in _notes(hass)
    for leak in ("Zażółć", "packages/cam.yaml", "rtsp_key", "0.0.0.0", "Administrators without MFA", "Found in"):
        assert leak not in text


# --- V5: remove → add keeps settings, reports and notification memory -----

async def test_remove_and_add_again_keeps_settings_and_history(
        hass: HomeAssistant, audit, hass_ws_client, hass_storage) -> None:
    options = {CONF_SHOW_PANEL: False, CONF_CREATE_REPAIRS: True, "notify_errors": True,
               "notify_warnings": True, "notify_services": ["mobile_app_phone"]}
    entry = await _setup(hass, options)
    client = await hass_ws_client(hass)
    await _call(client, type=f"{DOMAIN}/reports/import", storage_key="default", reports=[_report(1)])
    await hass.async_block_till_done()
    assert ERRORS_ID in _notes(hass)

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert ERRORS_ID not in _notes(hass) and WARNINGS_ID not in _notes(hass)
    assert REPORTS_KEY not in hass_storage and notifications.STORE_KEY not in hass_storage
    assert hass_storage[RECOVERY_KEY]["data"]["options"] == options

    # Added again: the same settings, reports and memory. The problems that are
    # still open are shown again quietly, as ongoing ones; phones get nothing.
    sent = _phone(hass)
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    again = MockConfigEntry(domain=DOMAIN, data={}, options={}, unique_id=DOMAIN)
    again.add_to_hass(hass)
    assert await hass.config_entries.async_setup(again.entry_id)
    await hass.async_block_till_done()
    assert dict(again.options) == options
    assert RECOVERY_KEY not in hass_storage
    assert _notes(hass)[ERRORS_ID]["title"] == "Config Auditor: 1 configuration error"
    assert _notes(hass)[WARNINGS_ID]["title"] == "Config Auditor: 1 warning"
    assert sent == []
    client = await hass_ws_client(hass)
    listed = await _call(client, type=f"{DOMAIN}/reports/list", storage_key="default")
    assert [item["id"] for item in listed["result"]["reports"]] == [_report(1)["id"]]


async def test_new_install_without_recovery_uses_defaults(hass: HomeAssistant, audit, hass_storage) -> None:
    entry = await _setup(hass)
    assert dict(entry.options) == {}
    assert RECOVERY_KEY not in hass_storage


def test_english_counts_use_singular_or_plural() -> None:
    """6.2.6: "1 new configuration error", "2 errors", never "error(s)"."""
    from custom_components.ha_config_auditor import notifications as n

    one = {"new": ["a"], "titles": {"a": "A"}, "total": 1, "active": {"a"}}
    two = {"new": ["a", "b"], "titles": {"a": "A", "b": "B"}, "total": 2, "active": {"a", "b"}}
    title, message = n.texts("fail", one, "en")
    assert title == "Config Auditor: 1 new configuration error"
    assert message.startswith("The audit found 1 new error; 1 error in total now.")
    title, message = n.texts("warning", two, "en")
    assert title == "Config Auditor: 2 new warnings"
    assert message.startswith("The audit found 2 new warnings; 2 warnings in total now.")
    title, message = n.open_texts("fail", one, "en")
    assert title == "Config Auditor: 1 configuration error" and message.startswith("1 configuration error remains.")
    title, message = n.open_texts("warning", two, "en")
    assert title == "Config Auditor: 2 warnings" and message.startswith("2 warnings remain.")
    for level in ("fail", "warning"):
        assert "(s)" not in "".join(n.texts(level, two, "en")) + "".join(n.open_texts(level, two, "en"))
    assert n.texts("fail", one, "pl")[0] == "Config Auditor: nowe błędy konfiguracji (1)"


async def test_send_test_notification_inactive_user_is_refused(hass: HomeAssistant, audit, hass_admin_user) -> None:
    await _setup(hass)
    await hass.auth.async_deactivate_user(hass_admin_user)
    for service in ("send_test_notification", "run_audit"):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(DOMAIN, service, {}, blocking=True,
                                           context=Context(user_id=hass_admin_user.id), return_response=True)
    assert notifications.TEST_NOTIFICATION_ID not in _notes(hass)


async def test_memory_that_was_not_written_is_tried_again(hass: HomeAssistant, audit, hass_storage, monkeypatch, caplog) -> None:
    """``Store.async_save`` only logs a full disk; the next audit writes what is missing."""
    real = Store.async_save

    async def swallowed(self, data):
        if self.key != notifications.STORE_KEY:
            await real(self, data)

    with monkeypatch.context() as patched:
        patched.setattr(Store, "async_save", swallowed)
        await _setup(hass)
        await _run(hass)
    assert notifications.STORE_KEY not in hass_storage
    assert "notification memory could not be stored" in caplog.text
    await _run(hass)
    assert hass_storage[notifications.STORE_KEY]["data"]["announced"]["fail"] == ["http_transport"]


def test_polish_notifications_name_every_check_in_polish() -> None:
    """The names are those of the Repairs issues; an English title never gets into a Polish message."""
    folder = Path(notifications.__file__).parent / "translations"
    issues = json.loads((folder / "pl.json").read_text(encoding="utf-8"))["issues"]
    details = {"new": sorted(KNOWN_FINDINGS), "active": KNOWN_FINDINGS, "total": len(KNOWN_FINDINGS),
               "titles": dict.fromkeys(KNOWN_FINDINGS, "English title")}
    for level in notifications.LEVELS:
        for build in (notifications.texts, notifications.open_texts):
            assert "English title" not in build(level, details, "pl")[1]
            assert "English title" in build(level, details, "en")[1]
    for item in KNOWN_FINDINGS:
        assert issues[f"finding_{item}"]["title"].casefold() == f"Config Auditor: {notifications.CHECKS_PL[item]}".casefold()
