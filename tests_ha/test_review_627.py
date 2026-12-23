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
from homeassistant.helpers.storage import Store

from custom_components.ha_config_auditor import button, manual_reports, websocket_api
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
