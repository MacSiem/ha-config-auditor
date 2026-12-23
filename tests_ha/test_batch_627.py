"""6.2.7: card files with a failing entry, damaged or restored memory files, Repairs errors."""

from __future__ import annotations

import json
import logging
import os
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.storage import Store, get_internal_store_manager
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ha_config_auditor import manual_reports, notifications, recovery
from custom_components.ha_config_auditor.const import CONF_CREATE_REPAIRS, DOMAIN
from tests_ha.test_integration import _setup
from tests_ha.test_notifications import ERRORS_ID, _findings, _notes, _run, audit  # noqa: F401
from tests_ha.test_review_627 import REAL_STORE

OPTIONS = {"notify_services": ["mobile_app_phone"]}


@pytest.fixture
def folder(hass, hass_ws_client, tmp_path):
    """The real Store on a real folder."""
    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir()
    with patch.multiple(Store, **REAL_STORE):
        yield tmp_path / ".storage"


def _phone(hass):
    sent = []

    async def send(call: ServiceCall) -> None:
        sent.append(call.data)

    hass.services.async_register("notify", "mobile_app_phone", send)
    return sent


async def test_card_files_are_served_when_the_entry_cannot_start(hass: HomeAssistant, hass_client) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    with patch.object(notifications.ProblemNotifier, "async_load", side_effect=RuntimeError("boom")):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    client = await hass_client()
    response = await client.get("/ha_config_auditor/ha-config-auditor.js")
    assert response.status == 200


def _memory(**changes):
    return json.dumps({"version": 1, "minor_version": 1, "key": notifications.STORE_KEY,
                       "data": {"version": 1, "announced": {"fail": ["http_transport"], "warning": []}}, **changes})


@pytest.mark.parametrize("damaged", [
    '{"version":1,"data":{', "[]", _memory(key="other"), _memory(data=None), _memory(data=[]),
], ids=["cut", "list", "key", "no-data", "data-list"])
async def test_damaged_notification_memory_is_kept_aside_and_phones_are_told_once(
        hass: HomeAssistant, audit, folder, caplog, damaged) -> None:  # noqa: F811
    path = folder / notifications.STORE_KEY
    path.write_text(damaged)
    sent = _phone(hass)
    with caplog.at_level(logging.WARNING):
        await _setup(hass, OPTIONS)
        await hass.async_block_till_done()
    assert ERRORS_ID in _notes(hass)
    # The phone may have never heard of it: one message, not repeated by the next audit or restart.
    assert [item["title"] for item in sent] == ["Config Auditor: 1 configuration error"]
    sent.clear()
    await _run(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert sent == []
    assert "notification memory unreadable" in caplog.text
    kept = [name for name in os.listdir(folder) if name.startswith(f"{notifications.STORE_KEY}.corrupt")]
    assert len(kept) == 1 and (folder / kept[0]).read_text() == damaged
    assert json.loads(path.read_text())["data"]["announced"]["fail"] == ["http_transport"]
    # A problem that is really new afterwards still reaches the phone.
    audit.report = _findings(("http_transport", "fail"), ("http_ip_ban", "fail"))
    await _run(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(sent) == 1


async def test_damaged_memory_without_problems_is_replaced(hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    path = folder / notifications.STORE_KEY
    path.write_text("[]")
    audit.report = _findings(("http_ip_ban", "pass"))
    await _setup(hass)
    await hass.async_block_till_done()
    assert json.loads(path.read_text())["data"]["announced"] == {"fail": [], "warning": []}


@pytest.mark.parametrize("which", ["notifications", "recovery"])
async def test_a_file_put_back_while_running_is_not_read_as_missing(hass: HomeAssistant, folder, which) -> None:
    await _setup(hass)
    await hass.async_block_till_done()
    store = (notifications.notification_store(hass) if which == "notifications" else recovery.recovery_store(hass))
    (folder / store.key).unlink(missing_ok=True)
    # What Home Assistant does at its start: it lists the folder once.
    await get_internal_store_manager(hass).async_initialize()
    get_internal_store_manager(hass)._invalidated.discard(store.key)
    assert await store.async_load() is None
    data = {"version": 1, "announced": {"fail": ["x"]}}
    (folder / store.key).write_text(json.dumps({"version": 1, "minor_version": 1, "key": store.key, "data": data}))
    assert await store.async_load() == data


async def test_a_repairs_error_does_not_leave_old_results(hass: HomeAssistant, audit) -> None:  # noqa: F811
    await _setup(hass, {CONF_CREATE_REPAIRS: True})
    await hass.async_block_till_done()
    audit.report = _findings(("http_ip_ban", "pass"))
    with patch("custom_components.ha_config_auditor.repairs.async_sync_issues", side_effect=RuntimeError("x")):
        await _run(hass)
    assert hass.states.get("sensor.config_auditor_errors").state == "0"


async def test_reports_are_serialised_outside_the_event_loop(hass: HomeAssistant) -> None:
    # Home Assistant 2025.2 has no such switch and always serialises in the executor.
    for store in (manual_reports.get_store(hass).store, recovery.recovery_store(hass)):
        assert getattr(store, "_serialize_in_event_loop", False) is False
