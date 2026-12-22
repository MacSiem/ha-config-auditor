"""Actions and commands exist without a loaded entry; a failed setup leaves nothing behind."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch

import pytest
from homeassistant.auth.const import GROUP_ID_READ_ONLY
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers.translation import async_get_translations
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.ha_config_auditor as integration
from custom_components.ha_config_auditor import frontend as card
from custom_components.ha_config_auditor.const import CARD_URL, DOMAIN, PANEL_URL_PATH, VERSION

SERVICES = ("run_audit", "send_test_notification")
COMMANDS = [
    {"type": f"{DOMAIN}/audit"},
    {"type": f"{DOMAIN}/audit/cached"},
    {"type": f"{DOMAIN}/reports/list", "storage_key": "default"},
    {"type": f"{DOMAIN}/reports/clear", "storage_key": "default"},
    {"type": f"{DOMAIN}/reports/import", "storage_key": "default", "reports": []},
]


async def _prepare(hass, options=None):
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data["lovelace"].resources
    await resources.async_load()
    resources.loaded = True
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options or {}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    return resources, entry


async def _assert_services_not_loaded(hass):
    for service in SERVICES:
        with pytest.raises(ServiceValidationError) as caught:
            await hass.services.async_call(DOMAIN, service, {}, blocking=True)
        assert (caught.value.translation_domain, caught.value.translation_key) == (DOMAIN, "not_loaded")


@pytest.mark.parametrize("state", ["unloaded", "never_added"])
async def test_actions_and_commands_say_not_loaded_after_the_permission_check(
    hass, hass_ws_client, hass_read_only_access_token, state
):
    if state == "unloaded":
        _resources, entry = await _prepare(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(entry.entry_id)
    else:
        assert await async_setup_component(hass, "http", {})
        assert await async_setup_component(hass, DOMAIN, {})
    await _assert_services_not_loaded(hass)
    admin = await hass_ws_client(hass)
    household = await hass_ws_client(hass, hass_read_only_access_token)
    for number, command in enumerate(COMMANDS, 1):
        await admin.send_json({"id": number, **command})
        error = (await admin.receive_json())["error"]
        assert (command["type"], error["code"]) == (command["type"], "not_loaded")
        assert (error["translation_domain"], error["translation_key"]) == (DOMAIN, "not_loaded")
        await household.send_json({"id": number, **command})
        assert (await household.receive_json())["error"]["code"] == "unauthorized"
    user = await hass.auth.async_create_user("Fixture readonly", group_ids=[GROUP_ID_READ_ONLY])
    for service in SERVICES:
        with pytest.raises(Unauthorized):
            await hass.services.async_call(DOMAIN, service, {}, blocking=True, context=Context(user_id=user.id))


async def test_not_loaded_message_is_translated(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    for language, expected in (("en", "Config Auditor is not loaded."), ("pl", "Config Auditor nie jest załadowany.")):
        strings = await async_get_translations(hass, language, "exceptions", [DOMAIN])
        assert strings[f"component.{DOMAIN}.exceptions.not_loaded.message"].startswith(expected)


@contextmanager
def _failing(hass, stage):
    """Make one setup step fail after everything before it has really happened."""
    error = RuntimeError(f"synthetic {stage} failure")
    if stage == "card":
        # After the card resource has been created, before the panel exists.
        with patch.object(card, "async_register_panel", side_effect=error):
            yield
    elif stage == "platforms":
        real_forward = hass.config_entries.async_forward_entry_setups

        async def forward(entry, platforms):
            await real_forward(entry, platforms)
            raise error

        with patch.object(hass.config_entries, "async_forward_entry_setups", forward):
            yield
    else:
        with patch.object(integration, "async_clear_issues", side_effect=error):
            yield


@pytest.mark.parametrize("stage", ["card", "platforms", "after_platforms"])
async def test_failed_setup_removes_what_it_created_and_reload_works(hass, stage, hass_storage):
    reports = {"version": 1, "key": f"{DOMAIN}.manual_reports", "data": {"users": {"u": {"default": []}}}}
    hass_storage[reports["key"]] = deepcopy(reports)
    resources, entry = await _prepare(hass, {"create_repairs": False})
    manual = deepcopy(await resources.async_create_item({"res_type": "module", "url": "/other.js"}))
    with _failing(hass, stage):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert list(resources.async_items()) == [manual]
    assert PANEL_URL_PATH not in hass.data.get(frontend.DATA_PANELS, {})
    assert entry.update_listeners == []
    assert [state for state in hass.states.async_all()
            if "config_auditor" in state.entity_id and state.state != "unavailable"] == []
    assert hass_storage[reports["key"]] == reports
    assert dict(entry.options) == {"create_repairs": False}
    await _assert_services_not_loaded(hass)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert [item["url"] for item in resources.async_items()] == ["/other.js", f"{CARD_URL}?v={VERSION}"]
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]
    await hass.services.async_call(DOMAIN, "run_audit", {}, blocking=True)


async def test_failed_setup_keeps_a_card_resource_that_existed_before(hass):
    resources, entry = await _prepare(hass)
    await resources.async_create_item({"res_type": "module", "url": f"{CARD_URL}?v={VERSION}"})
    before = deepcopy(list(resources.async_items()))
    with _failing(hass, "platforms"):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert list(resources.async_items()) == before


async def test_failed_setup_leaves_a_foreign_panel_alone(hass):
    _resources, entry = await _prepare(hass)
    assert await async_setup_component(hass, "frontend", {})
    frontend.async_register_built_in_panel(
        hass, "iframe", sidebar_title="Other", sidebar_icon="mdi:web",
        frontend_url_path=PANEL_URL_PATH, config={"url": "/x"},
    )
    with _failing(hass, "platforms"):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert hass.data[frontend.DATA_PANELS][PANEL_URL_PATH].component_name == "iframe"
