"""A damaged reports file and an integration disabled during a failing audit (6.2.7, second review)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store, get_internal_store_manager

from custom_components.ha_config_auditor import button, manual_reports, recovery, websocket_api
from tests_ha.test_integration import _setup
from tests_ha.test_manual_reports import _report

DAMAGED = '{"version":1,"minor_version":1,"key":"x","data":{"users":{"u":{"default":['


# The test harness replaces these with a dictionary in memory.
REAL_STORE = {name: getattr(Store, name) for name in ("_async_load", "_async_write_data", "async_remove")}


@pytest.fixture
def storage(hass, hass_ws_client, tmp_path) -> Iterator[Path]:
    """The real Store on a real folder."""
    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir()
    with patch.multiple(Store, **REAL_STORE):
        yield tmp_path / ".storage" / manual_reports.STORE_KEY


async def _ws(client, command, **data):
    await client.send_json_auto_id({"type": f"ha_config_auditor/reports/{command}", "storage_key": "default", **data})
    return await client.receive_json()


@pytest.mark.parametrize("way_back", ["confirmed", "restored"])
async def test_damaged_file_is_said_and_has_a_way_back(hass, hass_ws_client, storage, way_back) -> None:
    await _setup(hass)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    assert (await _ws(client, "import", reports=[_report(1)]))["success"]
    good = storage.read_text()
    storage.write_text(DAMAGED)

    # Every call says it, not only the first one, and none starts a new file.
    for command, data in (("list", {}), ("list", {}), ("import", {"reports": [_report(2)]}), ("clear", {})):
        answer = await _ws(client, command, **data)
        assert answer["success"] is False, command
        assert answer["error"]["code"] == "storage_damaged"
        assert answer["error"]["translation_key"] == "storage_damaged"
        assert not storage.exists()
    kept = [name for name in os.listdir(storage.parent) if name.startswith(f"{storage.name}.corrupt")]
    assert len(kept) == 1
    assert (storage.parent / kept[0]).read_text() == DAMAGED

    issues = [key for key in ir.async_get(hass).issues if key[1].startswith(f"storage_corruption_{manual_reports.STORE_KEY}_")]
    assert len(issues) == 1
    if way_back == "restored":
        storage.write_text(good)
        expected = [_report(1)["id"]]
    else:
        ir.async_delete_issue(hass, *issues[0])  # what confirming it in Repairs does
        expected = []
    assert [report["id"] for report in (await _ws(client, "list"))["result"]["reports"]] == expected
    assert (await _ws(client, "import", reports=[_report(2)]))["success"]
    assert len((await _ws(client, "list"))["result"]["reports"]) == len(expected) + 1
    assert (storage.parent / kept[0]).exists()


async def test_no_file_yet_is_an_empty_list(hass, storage) -> None:
    assert await manual_reports.ManualReportStore(hass).async_list("u", "default") == []


@pytest.mark.parametrize("change", ["disable", "reload"])
@pytest.mark.parametrize("path", ["websocket", "button"])
async def test_integration_stopped_during_a_failing_audit(hass, hass_ws_client, monkeypatch, caplog, path, change) -> None:
    entry = await _setup(hass)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    started, go = asyncio.Event(), asyncio.Event()

    async def fails(_hass):
        started.set()
        await go.wait()
        raise RuntimeError("boom")

    monkeypatch.setattr(websocket_api if path == "websocket" else button, "async_run_audit", fails)
    if path == "websocket":
        await client.send_json_auto_id({"type": "ha_config_auditor/audit"})
    else:
        entity = next(state.entity_id for state in hass.states.async_all("button"))
        press = hass.async_create_task(hass.services.async_call("button", "press", {"entity_id": entity}, blocking=True))
    await started.wait()
    if change == "disable":
        await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    else:
        await hass.config_entries.async_reload(entry.entry_id)
    go.set()
    if path == "websocket":
        answer = await client.receive_json()
        assert answer["error"]["code"] == "not_loaded"
    else:
        with pytest.raises(HomeAssistantError) as err:
            await press
        assert err.value.translation_key == "not_loaded"
    assert "AttributeError" not in caplog.text
    if change == "reload":
        await hass.async_block_till_done(wait_background_tasks=True)  # its own first audit
        assert not entry.runtime_data.audit_state.lock.locked()


async def _restart(hass) -> None:
    """What a start of Home Assistant does: the storage folder is listed anew, once."""
    manager = get_internal_store_manager(hass)
    manager.__init__(hass)
    await manager.async_initialize()
    manual_reports.forget_store(hass)


def _problems(hass) -> list:
    return [key for key in ir.async_get(hass).issues if key[1].startswith(f"storage_corruption_{manual_reports.STORE_KEY}_")]


FILES = ("good", "damaged", "missing", "restored", "restored-damaged", "restored-newer")


@pytest.mark.parametrize("action", ["list", "import", "clear"])
@pytest.mark.parametrize("issue", ["open", "confirmed", "ignored"])
@pytest.mark.parametrize("restarted", [False, True], ids=["running", "restarted"])
@pytest.mark.parametrize("file", FILES)
async def test_the_users_file_is_never_lost(hass, storage, file, restarted, issue, action) -> None:
    await _restart(hass)
    store = manual_reports.get_store(hass)
    await store.async_import("u", "default", [_report(1)])
    await store.async_import("other", "default", [_report(2)])
    good = storage.read_text()
    newer = good.replace('"version": 1', '"version": 9').replace('"version":1', '"version":9')
    assert newer != good
    # Damaged once: the issue is there. Then the state of the file, with the restart before it is put back.
    storage.write_text(DAMAGED)
    with pytest.raises(manual_reports.ReportStoreDamagedError):
        await store.async_list("u", "default")
    if file == "good":
        storage.write_text(good)
    if file == "damaged":
        storage.write_text(DAMAGED + "[")
    if restarted:
        await _restart(hass)
        store = manual_reports.get_store(hass)
    content = {"restored": good, "restored-damaged": DAMAGED + "[", "restored-newer": newer}.get(file)
    if content:
        storage.write_text(content)
    if issue == "confirmed":
        for key in _problems(hass):
            ir.async_delete_issue(hass, *key)
    if issue == "ignored":
        for key in _problems(hass):
            ir.async_ignore_issue(hass, *key, True)

    async def act():
        if action == "list":
            return [report["id"] for report in await store.async_list("u", "default")]
        if action == "import":
            return await store.async_import("u", "default", [_report(3)])
        return await store.async_clear("u", "default")

    def everything() -> list[str]:
        return [path.read_text() for path in storage.parent.iterdir() if path.name.startswith(storage.name)]

    if file in ("good", "restored"):
        result = await act()
        if action == "list":
            assert result == [_report(1)["id"]]
            assert storage.read_text() == good
        assert [r["id"] for r in await store.async_list("other", "default")] == [_report(2)["id"]]
        expected = {"list": 1, "import": 2, "clear": 0}[action]
        assert len(await store.async_list("u", "default")) == expected
    elif file == "missing":
        if issue == "open":
            with pytest.raises(manual_reports.ReportStoreDamagedError):
                await act()
            assert not storage.exists()
        else:
            await act()
            assert len(await store.async_list("u", "default")) == (action == "import")
    else:
        with pytest.raises(manual_reports.ReportStoreError):
            await act()
        with pytest.raises(manual_reports.ReportStoreError):
            await act()
        # In place, or set aside by Home Assistant: the same bytes are still there.
        assert (newer if file == "restored-newer" else DAMAGED + "[") in everything()
    assert DAMAGED in everything()


async def test_setup_after_removal_does_not_replace_a_file_put_back(hass, storage) -> None:
    store = manual_reports.get_store(hass)
    await store.async_import("u", "default", [_report(1)])
    good = storage.read_text()
    await store.async_clear("u", "default")
    await recovery.async_keep(hass, {}, {"manual_reports": store.store})
    await _restart(hass)
    storage.write_text(good)
    store = manual_reports.get_store(hass)
    await recovery.async_restore(hass, {"manual_reports": store.store})
    assert [r["id"] for r in await store.async_list("u", "default")] == [_report(1)["id"]]


async def test_second_removal_keeps_what_could_not_be_read(hass, storage) -> None:
    def stores():
        return {"manual_reports": manual_reports.get_store(hass).store}

    await manual_reports.get_store(hass).async_import("u", "default", [_report(1)])
    await recovery.async_keep(hass, {"show_panel": False, "create_repairs": True}, stores())
    await _restart(hass)
    storage.write_text(DAMAGED)
    assert await recovery.async_restore(hass, stores()) is None
    await recovery.async_keep(hass, {"create_repairs": False}, stores())
    assert storage.read_text() == DAMAGED
    # A good place again: the reports of the first removal come back.
    storage.unlink()
    assert await recovery.async_restore(hass, stores()) == {"show_panel": False, "create_repairs": False}
    assert [r["id"] for r in await manual_reports.get_store(hass).async_list("u", "default")] == [_report(1)["id"]]


async def test_removal_after_a_normal_return_keeps_the_current_reports(hass, storage) -> None:
    store = manual_reports.get_store(hass)
    for expected in (1, 2):
        await store.async_import("u", "default", [_report(expected)])
        await recovery.async_keep(hass, {}, {"manual_reports": store.store})
        await recovery.async_restore(hass, {"manual_reports": store.store})
        assert len(await store.async_list("u", "default")) == expected
    await store.async_clear("u", "default")
    await recovery.async_keep(hass, {}, {"manual_reports": store.store})
    await recovery.async_restore(hass, {"manual_reports": store.store})
    assert await store.async_list("u", "default") == []
