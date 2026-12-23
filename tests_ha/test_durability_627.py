"""6.2.7: reports saved during a removal, damaged memory and recovery files, local addresses."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ha_config_auditor import audit as audit_module, manual_reports, notifications, recovery
from custom_components.ha_config_auditor.const import DOMAIN
from tests_ha.test_batch_627 import OPTIONS, _memory, _phone, folder  # noqa: F401
from tests_ha.test_integration import _setup
from tests_ha.test_manual_reports import _report
from tests_ha.test_notifications import ERRORS_ID, _findings, _notes, _run, audit  # noqa: F401

ADDRESSES = json.loads((Path(__file__).parents[1] / "tests/fixtures/local-addresses.json").read_text(encoding="utf-8"))


async def _add_again(hass, options=None):
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options or {}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


@pytest.mark.parametrize("moment", ["before", "during"])
async def test_a_report_saved_while_the_entry_is_removed_is_not_lost(
        hass: HomeAssistant, folder, moment) -> None:  # noqa: F811
    entry = await _setup(hass)
    store = manual_reports.get_store(hass)
    await store.async_import("u", "default", [_report(1)])
    late = None
    real = recovery.async_save_confirmed

    async def slow_copy(target, data):
        nonlocal late
        if target.key == recovery.STORE_KEY and moment == "during":
            # The request passed the "loaded" check just before the removal.
            late = hass.async_create_task(store.async_import("u", "default", [_report(2)]))
            await asyncio.sleep(0.05)
        await real(target, data)

    if moment == "before":
        late = hass.async_create_task(store.async_import("u", "default", [_report(2)]))
    with patch.object(recovery, "async_save_confirmed", slow_copy):
        assert await hass.config_entries.async_remove(entry.entry_id)
    refused = False
    try:
        await late
    except manual_reports.ReportStoreError:
        refused = True  # the browser keeps the report and hands it over later
    await _add_again(hass)
    ids = {item["id"] for item in await manual_reports.get_store(hass).async_list("u", "default")}
    assert _report(1)["id"] in ids
    assert refused or _report(2)["id"] in ids
    assert refused is (moment == "during")


async def test_a_request_that_waited_for_the_removal_hears_not_loaded(
        hass: HomeAssistant, hass_ws_client, folder) -> None:  # noqa: F811
    await _setup(hass)
    client = await hass_ws_client(hass)
    async with manual_reports.get_store(hass).async_closing():
        await client.send_json_auto_id({"type": f"{DOMAIN}/reports/import", "storage_key": "default", "reports": [_report(1)]})
        await asyncio.sleep(0.05)
    answer = await client.receive_json()
    assert answer["success"] is False and answer["error"]["code"] == "not_loaded"


async def test_a_damaged_memory_is_not_replaced_until_its_copy_exists(
        hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    path = folder / notifications.STORE_KEY
    path.write_text("[]")
    sent = _phone(hass)

    def full_disk(_source, target):
        Path(target).write_text("[")
        raise OSError(28, "No space left on device")

    with patch.object(shutil, "copy2", full_disk):
        await _setup(hass, OPTIONS)
        await hass.async_block_till_done(wait_background_tasks=True)
        await _run(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert path.read_text() == "[]"
        assert [name for name in os.listdir(folder) if ".corrupt" in name] == []
        assert ERRORS_ID in _notes(hass)
        # Not yet: without a saved memory every restart would send it again.
        assert sent == []
    await _run(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    kept = [name for name in os.listdir(folder) if ".corrupt" in name]
    assert len(kept) == 1 and (folder / kept[0]).read_text() == "[]"
    assert json.loads(path.read_text())["data"]["announced"]["fail"] == ["http_transport"]
    assert len(sent) == 1
    await _run(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(sent) == 1


async def test_after_damage_phones_get_one_message_for_all_levels(hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    (folder / notifications.STORE_KEY).write_text(_memory(data=None))
    sent = _phone(hass)
    entry = await _setup(hass, {**OPTIONS, "notify_warnings": True})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(sent) == 1
    assert sent[0]["title"] == "Config Auditor: 1 configuration error"
    assert "1 configuration error remains" in sent[0]["message"] and "1 warning remains" in sent[0]["message"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    audit.report = _findings(("http_transport", "fail"), ("auth_admin_mfa", "warning"), ("http_trusted_proxies", "fail"))
    await _run(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [item["title"] for item in sent[1:]] == ["Config Auditor: 1 new configuration error"]


def _copy(**changes):
    return json.dumps({"version": 1, "minor_version": 1, "key": recovery.STORE_KEY,
                       "data": {"options": {"show_panel": False}, "stores": {}}, **changes})


@pytest.mark.parametrize("damaged", ["null", _copy(data=None), _copy(version=7), _copy(data=[]), _copy(data={"options": "x"}), "[]"],
                         ids=["null", "no-data", "version", "list", "options", "json-list"])
async def test_a_recovery_copy_that_cannot_be_understood_is_said_and_kept(
        hass: HomeAssistant, audit, folder, caplog, damaged) -> None:  # noqa: F811
    path = folder / recovery.STORE_KEY
    path.write_text(damaged)
    entry = await _setup(hass)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, recovery.ISSUE_UNREADABLE)
    assert issue is not None and issue.is_fixable and issue.is_persistent and not issue.translation_placeholders
    assert "could not understand its recovered settings" in caplog.text
    kept = [name for name in os.listdir(folder) if name.startswith(f"{recovery.STORE_KEY}.corrupt.")]
    assert len(kept) == 1 and (folder / kept[0]).read_text() == damaged
    # The new settings survive the next removal.
    hass.config_entries.async_update_entry(entry, options={"show_panel": False, "notify_warnings": True})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, recovery.ISSUE_UNREADABLE) is None
    again = await _add_again(hass)
    assert dict(again.options) == {"show_panel": False, "notify_warnings": True}


async def test_a_copy_damaged_before_the_removal_does_not_stop_it(hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    entry = await _setup(hass, {"show_panel": False})
    (folder / recovery.STORE_KEY).write_text("null")
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert dict((await _add_again(hass)).options) == {"show_panel": False}


async def test_a_recovery_copy_that_cannot_be_read_now_stays_in_place(hass: HomeAssistant, folder) -> None:  # noqa: F811
    path = folder / recovery.STORE_KEY
    path.write_text(_copy())
    store = recovery.recovery_store(hass)
    with patch.object(type(store), "async_load", side_effect=PermissionError("denied")):
        assert await recovery.async_restore(hass, {}, store) is None
        with pytest.raises(PermissionError):
            await recovery.async_keep(hass, {}, {}, store)
    assert path.read_text() == _copy()
    assert await recovery.async_restore(hass, {}) == {"show_panel": False}


@pytest.mark.parametrize("url", ADDRESSES["local"])
def test_local_address(url) -> None:
    """The same table as the card (tests/v627-apps.test.cjs)."""
    assert audit_module.is_local_url(url) is True


@pytest.mark.parametrize("url", ADDRESSES["public"])
def test_public_address(url) -> None:
    assert audit_module.is_local_url(url) is False


@pytest.mark.parametrize(("url", "status"), [
    ("http://ha.home:8123", "info"), ("http://nas:8123", "info"), ("http://100.101.1.1:8123", "info"),
    ("http://134744072", "fail"), ("http://example.org", "fail")])
async def test_transport_check_uses_the_shared_rules(hass: HomeAssistant, url, status) -> None:
    hass.config.external_url = url
    [finding] = await audit_module._check_transport(hass)
    assert finding.status == status
