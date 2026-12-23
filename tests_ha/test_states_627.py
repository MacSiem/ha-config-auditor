"""6.2.7: restart, closed notifications, silent phones, disabled entry, unwritable files, failing audits."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from custom_components.ha_config_auditor import confirmed_store, manual_reports, notifications, recovery
from custom_components.ha_config_auditor.const import CONF_CREATE_REPAIRS, DOMAIN
from tests_ha.test_integration import _setup
from tests_ha.test_manual_reports import _call, _report
from tests_ha.test_notifications import (  # noqa: F401 - audit is a fixture
    ERRORS_ID, THREE_ERRORS, _findings, _notes, _phone, _run, audit,
)

PHONE = {"notify_services": ["mobile_app_phone"]}


async def _restart(hass, entry):
    """What a restart does to us: unload, HA forgets its notifications, the entry loads again."""
    hass.set_state(CoreState.stopping)
    _notes(hass).clear()
    await hass.config_entries.async_unload(entry.entry_id)
    hass.data.pop(notifications.SHOWN, None)
    hass.set_state(CoreState.running)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_restart_brings_the_notification_back_without_phones(hass: HomeAssistant, audit) -> None:
    sent = _phone(hass)
    audit.report = _findings(*THREE_ERRORS)
    entry = await _setup(hass, PHONE)
    assert len(sent) == 1
    await _restart(hass, entry)
    note = _notes(hass)[ERRORS_ID]
    assert note["title"] == "Config Auditor: 3 configuration errors"
    assert note["message"].startswith("3 configuration errors remain.")
    assert len(sent) == 1, "an ongoing problem is not sent to phones again"
    created = note["created_at"]
    await _run(hass)
    assert _notes(hass)[ERRORS_ID]["created_at"] == created, "and it is written only once"


async def test_closed_by_the_user_stays_closed_after_a_restart(hass: HomeAssistant, audit, hass_storage) -> None:
    sent = _phone(hass)
    audit.report = _findings(*THREE_ERRORS)
    entry = await _setup(hass, PHONE)
    persistent_notification.async_dismiss(hass, ERRORS_ID)
    await hass.async_block_till_done()
    assert len(hass_storage[notifications.STORE_KEY]["data"]["dismissed"]["fail"]) == 3, "stored at once"
    await _restart(hass, entry)
    assert ERRORS_ID not in _notes(hass)
    # Fewer problems are no reason to come back; a new one is.
    audit.report = _findings(*THREE_ERRORS[:2])
    await _run(hass)
    assert ERRORS_ID not in _notes(hass) and len(sent) == 1
    audit.report = _findings(*THREE_ERRORS[:2], ("yaml_plaintext_secrets", "fail"))
    await _run(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ERRORS_ID in _notes(hass) and len(sent) == 2
    # The new one is solved, the rest was closed before.
    audit.report = _findings(*THREE_ERRORS[:2])
    await _run(hass)
    assert ERRORS_ID not in _notes(hass) and len(sent) == 2


async def test_home_assistant_stopping_is_not_the_user(hass: HomeAssistant, audit, hass_storage) -> None:
    await _setup(hass)
    hass.set_state(CoreState.stopping)
    persistent_notification.async_dismiss(hass, ERRORS_ID)
    hass.set_state(CoreState.running)
    await hass.async_block_till_done()
    assert "dismissed" not in hass_storage[notifications.STORE_KEY]["data"]


async def test_a_check_that_cannot_run_after_a_restart_is_not_shown_as_a_raw_id(hass: HomeAssistant, audit) -> None:
    entry = await _setup(hass)
    audit.report = _findings(("http_transport", "skipped"))
    await _restart(hass, entry)
    note = _notes(hass)[ERRORS_ID]
    assert "http_transport" not in note["message"]
    assert "could not be checked this time: 1" in note["message"]


async def test_a_phone_that_does_not_answer_holds_up_nothing(hass: HomeAssistant, audit, monkeypatch, caplog) -> None:
    monkeypatch.setattr(notifications, "SEND_TIMEOUT", 0.05)
    waiting = asyncio.Event()
    sent = _phone(hass)

    async def silent(_call: ServiceCall) -> None:
        waiting.set()
        await asyncio.Event().wait()

    hass.services.async_register("notify", "mobile_app_silent", silent)
    async with asyncio.timeout(5):
        await _setup(hass, {"notify_services": ["mobile_app_silent", "mobile_app_phone"]})
        await waiting.wait()
        # The audit is finished and the next one runs while the phone is silent.
        assert (await _run(hass, return_response=True))["counts"]["fail"] == 1
        assert len(sent) == 1, "the other phone does not wait either"
        result = await hass.services.async_call(DOMAIN, "send_test_notification", {}, blocking=True, return_response=True)
        assert result == {"status": "partial", "delivered": 2, "skipped": 1}
        await asyncio.sleep(0.1)
    assert "could not send to notify.mobile_app_silent: no answer" in caplog.text


async def test_disabling_takes_notifications_and_repairs_down(hass: HomeAssistant, audit) -> None:
    sent = _phone(hass)
    entry = await _setup(hass, {**PHONE, CONF_CREATE_REPAIRS: True})
    assert ERRORS_ID in _notes(hass) and ir.async_get(hass).async_get_issue(DOMAIN, "finding_http_transport")
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert ERRORS_ID not in _notes(hass)
    assert not [key for key in ir.async_get(hass).issues if key[0] == DOMAIN]
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await hass.async_block_till_done()
    assert ERRORS_ID in _notes(hass) and len(sent) == 1


async def test_hidden_panel_is_not_recommended(hass: HomeAssistant, audit) -> None:
    await _setup(hass, {"show_panel": False})
    message = _notes(hass)[ERRORS_ID]["message"]
    assert "sidebar" not in message and "dashboard with the Config Auditor card" in message


async def test_every_way_to_start_an_audit_reports_a_failure(hass: HomeAssistant, audit, hass_ws_client, monkeypatch) -> None:
    await _setup(hass)
    audit.error = OSError("disk")
    monkeypatch.setattr("custom_components.ha_config_auditor.websocket_api.async_run_audit", audit)
    monkeypatch.setattr("custom_components.ha_config_auditor.button.async_run_audit", audit)
    error = (await _call(await hass_ws_client(hass), type=f"{DOMAIN}/audit"))["error"]
    assert (error["code"], error["translation_key"]) == ("audit_failed", "audit_failed")
    button = next(state.entity_id for state in hass.states.async_all("button"))
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert caught.value.translation_key == "audit_failed"
    with pytest.raises(HomeAssistantError):
        await _run(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "audit_failed").translation_placeholders["count"] == "3"


async def test_unwritten_or_unreadable_reports_have_their_own_answer(
        hass: HomeAssistant, audit, hass_ws_client, hass_storage, monkeypatch) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    real = Store.async_save

    async def swallowed(self, data):
        if self.key != manual_reports.STORE_KEY:
            await real(self, data)

    with monkeypatch.context() as patched:
        patched.setattr(Store, "async_save", swallowed)
        answer = await _call(client, type=f"{DOMAIN}/reports/import", storage_key="default", reports=[_report(1)])
        assert (answer["error"]["code"], answer["error"]["translation_key"]) == ("storage_error", "storage_error")
    foreign = {"version": 1, "minor_version": 1, "key": manual_reports.STORE_KEY, "data": {"users": ["?"]}}
    hass_storage[manual_reports.STORE_KEY] = foreign
    for command in ("list", "clear"):
        answer = await _call(client, type=f"{DOMAIN}/reports/{command}", storage_key="default")
        assert answer["error"]["code"] == "storage_error"
    assert hass_storage[manual_reports.STORE_KEY]["data"] == {"users": ["?"]}


async def test_removal_keeps_the_originals_when_the_copy_was_not_written(
        hass: HomeAssistant, hass_storage, monkeypatch) -> None:
    store = Store(hass, 1, "synthetic.reports")
    await store.async_save({"users": {}})
    real = Store.async_save

    async def swallowed(self, data):
        if self.key != recovery.STORE_KEY:
            await real(self, data)

    monkeypatch.setattr(Store, "async_save", swallowed)
    with pytest.raises(confirmed_store.StoreWriteError):
        await recovery.async_keep(hass, {}, {"manual_reports": store})
    assert hass_storage["synthetic.reports"]["data"] == {"users": {}}
