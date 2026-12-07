"""6.2.2 in a real core: one source of the card, no repair, YAML never edited.

T3/T3a/T3b (both installed, tie and skew), T4/T5/T5a (HACS Remove, Update and
download again while HA runs), T6 (integration removed or disabled), T7/T7a
(YAML) and T10 (the 6.2.1 repair still registered) of the HACS simulation.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.components import frontend
from homeassistant.components.lovelace import const as lovelace_const
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.ha_config_auditor import frontend as card
from custom_components.ha_config_auditor.const import CARD_URL, DOMAIN, PANEL_URL_PATH, VERSION

OWN = f"{CARD_URL}?v={VERSION}"
HACS_URL = "/hacsfiles/ha-config-auditor/ha-config-auditor.js?hacstag=1181460297"
COMMUNITY = "/local/community/ha-config-auditor/ha-config-auditor.js"
UNRELATED_URL = "/local/community/Bubble-Card/bubble-card.js"


@pytest.fixture(autouse=True)
def config_dir(hass, tmp_path: Path):
    hass.config.config_dir = str(tmp_path)
    return tmp_path


@pytest.fixture
def fast_reconcile(monkeypatch):
    monkeypatch.setattr(card, "RECONCILE_DELAY", 0)


def _plugin(hass, version):
    """Write or remove the Dashboard (HACS plugin) download, as HACS does."""
    path = Path(hass.config.path("www", "community", "ha-config-auditor", "ha-config-auditor.js"))
    if version is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"/* HA Tools split — ha-config-auditor v{version} — single-tool standalone repo */\n")


def _yaml(resources):
    """YAML-managed resources (resource_mode since 2025.x, mode before)."""
    key = "resource_mode" if hasattr(lovelace_const, "CONF_RESOURCE_MODE") else "mode"
    return {"lovelace": {key: "yaml", "resources": resources}}


def _shift(delta):
    major, minor, patch_ = (int(part) for part in VERSION.split("."))
    return f"{major}.{minor}.{patch_ + delta}"


async def _resources(hass, *urls):
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data["lovelace"].resources
    await resources.async_load()
    resources.loaded = True
    return resources, [(await resources.async_create_item({"res_type": "module", "url": url}))["id"] for url in urls]


async def _entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _items(hass):
    return [(item["id"], item["url"]) for item in hass.data["lovelace"].resources.async_items()]


def _issues(hass):
    return [issue_id for (domain, issue_id) in ir.async_get(hass).issues if domain == DOMAIN]


def _module_url(hass):
    return hass.data[frontend.DATA_PANELS][PANEL_URL_PATH].config["_panel_custom"]["module_url"]


def _extra(hass):
    return list(hass.data[frontend.DATA_EXTRA_MODULE_URL].urls)


async def _settle(hass):
    # The reconcile runs as a background task after the change notification.
    for _ in range(3):
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("legacy_url", [HACS_URL, COMMUNITY])
async def test_same_version_is_switched_in_place_without_repair(hass, hass_storage, legacy_url):
    """T3: one resource, the integration's, with the Dashboard resource's ID."""
    _plugin(hass, VERSION)
    resources, (legacy, other) = await _resources(hass, legacy_url, UNRELATED_URL)
    entry = await _entry(hass)
    assert _items(hass) == [(legacy, OWN), (other, UNRELATED_URL)]
    assert _issues(hass) == [] and _extra(hass) == []
    assert _module_url(hass) == OWN
    # A reload changes nothing and adds nothing.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _items(hass) == [(legacy, OWN), (other, UNRELATED_URL)]
    # T6: removing the integration hands the same resource back to the Dashboard download.
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _items(hass) == [(legacy, f"{COMMUNITY}?v={VERSION}"), (other, UNRELATED_URL)]
    assert card.RESOURCE_STORE_KEY not in hass_storage, "a later installation starts clean"


async def test_newer_dashboard_download_keeps_its_resource_and_the_panel_follows(hass):
    """T3a: the newer copy wins; the HACS resource stays as HACS set it."""
    _plugin(hass, _shift(1))
    resources, (own, hacs) = await _resources(hass, OWN, HACS_URL)
    entry = await _entry(hass)
    assert _items(hass) == [(hacs, HACS_URL)]
    assert _module_url(hass) == HACS_URL, "panel and dashboards import one module"
    assert _issues(hass) == [] and _extra(hass) == []
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _items(hass) == [(hacs, HACS_URL)]


async def test_newer_integration_switches_the_dashboard_resource_in_place(hass):
    """T3b."""
    _plugin(hass, _shift(-1))
    resources, (hacs,) = await _resources(hass, HACS_URL)
    await _entry(hass)
    assert _items(hass) == [(hacs, OWN)]


async def test_resource_changes_are_followed_without_restart(hass, fast_reconcile):
    """T4/T5/T5a: the resource collection listener keeps one source."""
    _plugin(hass, VERSION)
    resources, (hacs,) = await _resources(hass, HACS_URL)
    entry = await _entry(hass)
    assert _items(hass) == [(hacs, OWN)]
    # Download again (same version): HACS adds its resource again.
    await resources.async_create_item({"res_type": "module", "url": HACS_URL})
    await _settle(hass)
    assert _items(hass) == [(hacs, OWN)]
    # Update to a newer version: new file, then HACS adds its resource.
    _plugin(hass, _shift(2))
    await resources.async_create_item({"res_type": "module", "url": HACS_URL + "2"})
    await _settle(hass)
    assert [url for _, url in _items(hass)] == [HACS_URL + "2"]
    assert _module_url(hass) == HACS_URL + "2"
    # Remove in HACS: files first, then its resource. The integration's comes back at once.
    _plugin(hass, None)
    await resources.async_delete_item(resources.async_items()[0]["id"])
    await _settle(hass)
    assert [url for _, url in _items(hass)] == [OWN]
    assert _module_url(hass) == OWN
    assert _issues(hass) == [] and _extra(hass) == []
    # After unload nothing follows any more.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await resources.async_create_item({"res_type": "module", "url": HACS_URL})
    await _settle(hass)
    assert [url for _, url in _items(hass)] == [OWN, HACS_URL]


async def test_retired_repair_of_621_is_removed_on_update(hass):
    """T10: the 6.2.1 repair switched the resource; its issue is still registered."""
    _plugin(hass, VERSION)
    resources, (hacs,) = await _resources(hass, f"{CARD_URL}?v=6.2.1")
    ir.async_create_issue(hass, DOMAIN, "legacy_card_resource", is_fixable=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="legacy_card_resource")
    assert _issues(hass) == ["legacy_card_resource"]
    assert await async_setup_component(hass, DOMAIN, {})
    await _entry(hass)
    assert _issues(hass) == []
    assert _items(hass) == [(hacs, OWN)]


async def test_retired_repair_left_open_is_removed_and_the_resource_switched(hass):
    """T10 (b): the repair was never submitted; the HACS resource is switched in place."""
    _plugin(hass, VERSION)
    resources, (hacs,) = await _resources(hass, HACS_URL)
    ir.async_create_issue(hass, DOMAIN, "legacy_card_resource", is_fixable=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="legacy_card_resource")
    assert await async_setup_component(hass, DOMAIN, {})
    await _entry(hass)
    assert _issues(hass) == []
    assert _items(hass) == [(hacs, OWN)]


async def test_disabling_the_integration_hands_the_card_back(hass):
    _plugin(hass, VERSION)
    resources, (hacs,) = await _resources(hass, HACS_URL)
    entry = await _entry(hass)
    assert _items(hass) == [(hacs, OWN)]
    assert await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _items(hass) == [(hacs, f"{COMMUNITY}?v={VERSION}")]
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]
    assert await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await hass.async_block_till_done()
    assert _items(hass) == [(hacs, OWN)]


@pytest.mark.parametrize("url", [
    "/local/my-cards/ha-config-auditor.js",
    "/local/community/ha-config-auditor-fork/ha-config-auditor.js",
])
async def test_a_copy_at_another_path_is_left_to_the_administrator(hass, url):
    resources, (manual, other) = await _resources(hass, url, UNRELATED_URL)
    entry = await _entry(hass)
    assert _items(hass) == [(manual, url), (other, UNRELATED_URL)], "nothing added next to it"
    assert _issues(hass) == [] and _extra(hass) == []
    await resources.async_delete_item(manual)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert [u for _, u in _items(hass)] == [UNRELATED_URL, OWN]
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _items(hass) == [(other, UNRELATED_URL)]


async def test_yaml_without_the_card_gets_the_module_and_no_repair(hass):
    """T7a: YAML is never edited; the integration adds its module and raises nothing."""
    assert await async_setup_component(hass, "lovelace", _yaml([]))
    entry = await _entry(hass)
    assert _extra(hass) == [OWN]
    assert _module_url(hass) == OWN
    assert _issues(hass) == []
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _extra(hass) == [] and _issues(hass) == []


async def test_yaml_with_the_integration_card_listed_adds_nothing(hass):
    assert await async_setup_component(hass, "lovelace", _yaml([{"url": OWN, "type": "module"}]))
    await _entry(hass)
    assert _extra(hass) == [] and _issues(hass) == []


async def test_yaml_dashboard_download_is_followed_on_disk(hass, fast_reconcile):
    """T7: YAML lists the Dashboard download; removing it brings the module without a restart."""
    _plugin(hass, VERSION)
    assert await async_setup_component(hass, "lovelace", _yaml([{"url": HACS_URL, "type": "module"}]))
    await _entry(hass)
    assert _extra(hass) == [] and _issues(hass) == []
    assert _module_url(hass) == HACS_URL
    _plugin(hass, None)
    async_fire_time_changed(hass, dt_util.utcnow() + card.YAML_RECHECK_INTERVAL)
    await _settle(hass)
    assert _extra(hass) == [OWN]
    assert _module_url(hass) == OWN
    _plugin(hass, VERSION)
    async_fire_time_changed(hass, dt_util.utcnow() + 2 * card.YAML_RECHECK_INTERVAL)
    await _settle(hass)
    assert _extra(hass) == []
    assert [item["url"] for item in hass.data["lovelace"].resources.async_items()] == [HACS_URL]
