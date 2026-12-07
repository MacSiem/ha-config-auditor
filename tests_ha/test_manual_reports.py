"""6.2.1: manual reports imported from the browser into the integration's Store."""

from __future__ import annotations

from copy import deepcopy

import pytest
from homeassistant.core import HomeAssistant

from custom_components.ha_config_auditor.const import DOMAIN
from custom_components.ha_config_auditor.manual_reports import CATEGORIES, STORE_KEY
from tests_ha.test_integration import _setup

CHECKS = [{"id": f"check_{i}", "category": CATEGORIES[i % len(CATEGORIES)], "status": "success", "severity": "pass"}
          for i in range(5)]


def _report(index: int) -> dict:
    return {
        "schema": 1, "method": "config-findings-v1", "id": f"r-{index:032x}",
        "timestamp": f"2026-12-0{index}T08:00:00.000Z", "scope": "current-card-audit",
        "source": "browser-and-config-auditor", "serverVersion": "6.2.0", "status": "success",
        "counts": {"success": 5, "partial": 0, "unconfirmed": 0, "error": 0, "not_checked": 0, "no_data": 0},
        "checks": deepcopy(CHECKS), "limits": ["finding_only_missing_not_resolved", "no_remote_probe", "bounded_server_scan"],
        "context": {"owner": "c-" + "a" * 32, "instance": "c-" + "b" * 32, "scope": "c-" + "c" * 32, "source": "browser_session"},
    }


async def _call(client, **msg):
    await client.send_json_auto_id(msg)
    return await client.receive_json()


async def test_import_is_idempotent_and_listed_per_user(hass: HomeAssistant, hass_ws_client, hass_admin_user, hass_storage) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    first = await _call(client, type=f"{DOMAIN}/reports/import", storage_key="default", reports=[_report(1), _report(2)])
    assert first["success"], first
    assert first["result"] == {"imported": 2, "total": 2}
    again = await _call(client, type=f"{DOMAIN}/reports/import", storage_key="default", reports=[_report(2), _report(1)])
    assert again["result"] == {"imported": 0, "total": 2}
    listed = await _call(client, type=f"{DOMAIN}/reports/list", storage_key="default")
    assert [report["id"] for report in listed["result"]["reports"]] == [_report(2)["id"], _report(1)["id"]]
    assert listed["result"]["reports"][0] == _report(2), "stored exactly as validated"
    other_scope = await _call(client, type=f"{DOMAIN}/reports/list", storage_key="kitchen")
    assert other_scope["result"] == {"reports": []}
    await hass.async_block_till_done()
    # Stored under the user's ID, not readable by another account.
    stored = hass_storage[STORE_KEY]["data"]["users"]
    assert list(stored) == [client_user_id(hass, stored)]
    cleared = await _call(client, type=f"{DOMAIN}/reports/clear", storage_key="default")
    assert cleared["result"] == {"removed": 2}
    assert (await _call(client, type=f"{DOMAIN}/reports/list", storage_key="default"))["result"] == {"reports": []}


def client_user_id(hass, stored):
    (user_id,) = stored
    return user_id


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(schema=2),
    lambda r: r.update(schema=True),
    lambda r: r.update(method="raw"),
    lambda r: r.update(id="r-123"),
    lambda r: r.update(extra="kept?"),
    lambda r: r["checks"][0].update(title="Front door token"),
    lambda r: r["checks"][0].update(status="fixed"),
    lambda r: r.update(checks=[]),
    lambda r: r.update(checks=r["checks"] * 20),
    lambda r: r["counts"].update(error=-1),
    lambda r: r.update(context={"owner": "admin-user-id"}),
    lambda r: r.pop("timestamp"),
])
async def test_bad_schema_is_rejected_and_nothing_is_stored(hass: HomeAssistant, hass_ws_client, hass_storage, mutate) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    bad = _report(1)
    mutate(bad)
    reply = await _call(client, type=f"{DOMAIN}/reports/import", storage_key="default", reports=[_report(2), bad])
    assert not reply["success"] and reply["error"]["code"] == "invalid_format"
    listed = await _call(client, type=f"{DOMAIN}/reports/list", storage_key="default")
    assert listed["result"] == {"reports": []}


async def test_size_limits(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    too_many = [_report(1)] * 21
    reply = await _call(client, type=f"{DOMAIN}/reports/import", storage_key="default", reports=too_many)
    assert reply["error"]["code"] == "invalid_format"
    reply = await _call(client, type=f"{DOMAIN}/reports/import", storage_key="k" * 65, reports=[_report(1)])
    assert reply["error"]["code"] == "invalid_format"


async def test_non_admin_is_unauthorized(hass: HomeAssistant, hass_ws_client, hass_read_only_access_token) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for msg in ({"type": f"{DOMAIN}/reports/import", "storage_key": "default", "reports": [_report(1)]},
                {"type": f"{DOMAIN}/reports/list", "storage_key": "default"},
                {"type": f"{DOMAIN}/reports/clear", "storage_key": "default"}):
        reply = await _call(client, **msg)
        assert not reply["success"] and reply["error"]["code"] == "unauthorized", msg


async def test_reports_are_removed_with_the_integration(hass: HomeAssistant, hass_ws_client, hass_storage) -> None:
    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    await _call(client, type=f"{DOMAIN}/reports/import", storage_key="default", reports=[_report(1)])
    await hass.async_block_till_done()
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert STORE_KEY not in hass_storage
