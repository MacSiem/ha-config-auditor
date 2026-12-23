"""6.2.7: what the third review found: the removal, and one message after damaged memory."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import issue_registry as ir

from custom_components.ha_config_auditor import notifications, recovery
from custom_components.ha_config_auditor.const import DOMAIN
from tests_ha.test_batch_627 import OPTIONS, _phone, folder  # noqa: F401
from tests_ha.test_integration import _setup
from tests_ha.test_notifications import _findings, _run, audit  # noqa: F401

BOTH = {"notify_services": ["mobile_app_phone", "mobile_app_tablet"]}


async def _settle(hass):
    await hass.async_block_till_done(wait_background_tasks=True)


async def _damaged(hass, folder, options=OPTIONS):  # noqa: F811
    (folder / notifications.STORE_KEY).write_text("[]")
    entry = await _setup(hass, options)
    await _settle(hass)
    return entry


async def test_an_unknown_copy_met_during_a_removal_is_only_logged(hass: HomeAssistant, audit, folder, caplog) -> None:  # noqa: F811
    entry = await _setup(hass, {"show_panel": False})
    (folder / recovery.STORE_KEY).write_text(json.dumps({"version": 1, "minor_version": 1, "key": recovery.STORE_KEY, "data": []}))
    assert await hass.config_entries.async_remove(entry.entry_id)
    await _settle(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, recovery.ISSUE_UNREADABLE) is None
    assert "recovery" in caplog.text.lower()


async def test_a_phone_that_registers_later_gets_the_message_once(hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    entry = await _damaged(hass, folder)
    assert json.loads((folder / notifications.STORE_KEY).read_text())["data"]["summary"] == ["mobile_app_phone"]
    # Also after a restart in between.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await _settle(hass)
    sent = _phone(hass)
    for _ in range(3):
        await _run(hass)
        await _settle(hass)
    assert [item["title"] for item in sent] == ["Config Auditor: 1 configuration error"]
    assert "summary" not in json.loads((folder / notifications.STORE_KEY).read_text())["data"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await _settle(hass)
    assert len(sent) == 1


async def test_a_message_that_was_not_taken_is_sent_again_to_that_phone_only(hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    sent, tries = _phone(hass), []

    async def tablet(call: ServiceCall) -> None:
        tries.append(call.data)
        if len(tries) == 1:
            raise RuntimeError("offline")

    hass.services.async_register("notify", "mobile_app_tablet", tablet)
    await _damaged(hass, folder, BOTH)
    assert (len(sent), len(tries)) == (1, 1)
    # The phone hears only what is new; the tablet everything that is open.
    audit.report = _findings(("http_transport", "fail"), ("http_ip_ban", "fail"))
    await _run(hass)
    await _settle(hass)
    assert [item["title"] for item in sent[1:]] == ["Config Auditor: 1 new configuration error"]
    assert [item["title"] for item in tries[1:]] == ["Config Auditor: 2 configuration errors"]
    await _run(hass)
    await _settle(hass)
    assert (len(sent), len(tries)) == (2, 2)


async def test_a_message_still_on_its_way_is_not_doubled(hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    sent, release = [], asyncio.Event()

    async def slow(call: ServiceCall) -> None:
        sent.append(call.data)
        await release.wait()

    hass.services.async_register("notify", "mobile_app_phone", slow)
    (folder / notifications.STORE_KEY).write_text("[]")
    entry = await _setup(hass, OPTIONS)
    await hass.async_block_till_done()
    await _run(hass)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    release.set()
    await _settle(hass)
    await _run(hass)
    await _settle(hass)
    assert len(sent) == 1


async def test_nothing_is_sent_when_the_problem_is_gone_before_the_phone_is_there(hass: HomeAssistant, audit, folder) -> None:  # noqa: F811
    await _damaged(hass, folder)
    audit.report = _findings(("http_transport", "pass"))
    await _run(hass)
    sent = _phone(hass)
    audit.report = _findings(("http_transport", "fail"))
    await _run(hass)
    await _settle(hass)
    assert [item["title"] for item in sent] == ["Config Auditor: 1 new configuration error"]


def test_the_polish_message_names_the_dashboard() -> None:
    assert "otwórz pulpit z kartą Config Auditor" in json.dumps(notifications.TEXT, ensure_ascii=False)
