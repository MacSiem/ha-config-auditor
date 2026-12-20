"""Config Auditor running inside a real Home Assistant core."""

from __future__ import annotations

import asyncio
from ipaddress import ip_network
from pathlib import Path
from types import SimpleNamespace

import pytest

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ha_config_auditor import audit
from custom_components.ha_config_auditor import websocket_api as auditor_ws
from custom_components.ha_config_auditor import frontend as auditor_frontend
from custom_components.ha_config_auditor.const import (
    CARD_URL,
    CONF_CREATE_REPAIRS,
    CONF_SHOW_PANEL,
    DOMAIN,
    PANEL_URL_PATH,
    VERSION,
)


async def _setup(hass: HomeAssistant, options: dict | None = None) -> MockConfigEntry:
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options or {}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _by_id(report: dict) -> dict[str, dict]:
    return {finding["id"]: finding for finding in report["findings"]}


async def test_user_flow_is_single_instance(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Config Auditor"
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert again["type"] is FlowResultType.ABORT


async def test_setup_registers_card_resource_and_admin_panel(hass: HomeAssistant) -> None:
    await _setup(hass)
    resources = hass.data["lovelace"].resources
    urls = [item["url"] for item in resources.async_items()]
    assert urls == [f"{CARD_URL}?v={VERSION}"]
    panel = hass.data[frontend.DATA_PANELS][PANEL_URL_PATH]
    assert panel.require_admin is True
    # 6.2.1: the panel element is defined by this bundle even when an older
    # HACS copy of the card already owns the card's element name.
    assert panel.config["_panel_custom"]["name"] == "ha-config-auditor-panel"


async def test_existing_hacs_resource_is_switched_in_place_not_duplicated(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data["lovelace"].resources
    await resources.async_load()
    resources.loaded = True
    hacs = await resources.async_create_item(
        {"res_type": "module", "url": "/hacsfiles/ha-config-auditor/ha-config-auditor.js?hacstag=1"}
    )
    await _setup(hass)
    # 6.2.2: one resource, same ID, the integration's copy; no repair.
    assert [(item["id"], item["url"]) for item in resources.async_items()] == [(hacs["id"], f"{CARD_URL}?v={VERSION}")]
    assert ir.async_get(hass).async_get_issue(DOMAIN, "legacy_card_resource") is None


async def test_preexisting_versioned_resource_is_updated(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data["lovelace"].resources
    await resources.async_load()
    resources.loaded = True
    await resources.async_create_item({"res_type": "module", "url": f"{CARD_URL}?v=5.9.9"})
    await _setup(hass)
    assert [item["url"] for item in resources.async_items()] == [f"{CARD_URL}?v={VERSION}"]


async def test_taken_panel_path_is_left_alone(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "frontend", {})
    frontend.async_register_built_in_panel(
        hass, "iframe", sidebar_title="Other", sidebar_icon="mdi:web", frontend_url_path=PANEL_URL_PATH, config={"url": "/x"}
    )
    entry = await _setup(hass)
    assert hass.data[frontend.DATA_PANELS][PANEL_URL_PATH].component_name == "iframe"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]


async def test_panel_option_off_and_unload_removes_panel(hass: HomeAssistant) -> None:
    entry = await _setup(hass, {CONF_SHOW_PANEL: False})
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]
    hass.config_entries.async_update_entry(entry, options={CONF_SHOW_PANEL: True})
    await hass.async_block_till_done()
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]


async def test_remove_entry_removes_own_resource(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert list(hass.data["lovelace"].resources.async_items()) == []


async def test_yaml_fallback_removes_only_owned_module_on_unload(hass: HomeAssistant, monkeypatch) -> None:
    monkeypatch.setattr(auditor_frontend, "_lovelace_mode", lambda _hass: "yaml")
    entry = await _setup(hass)
    modules = hass.data[frontend.DATA_EXTRA_MODULE_URL]
    owned = f"{CARD_URL}?v={VERSION}"
    assert owned in modules.urls
    frontend.add_extra_js_url(hass, "/local/foreign-module.js")
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert owned not in modules.urls
    assert "/local/foreign-module.js" in modules.urls
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert owned in modules.urls


async def test_ws_audit_is_admin_only(hass: HomeAssistant, hass_ws_client, hass_read_only_access_token) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/audit"})
    msg = await client.receive_json()
    assert msg["success"] is False
    assert msg["error"]["code"] == "unauthorized"


async def test_ws_audit_reports_real_state(hass: HomeAssistant, hass_ws_client, hass_admin_user) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/audit"})
    msg = await client.receive_json()
    assert msg["success"] is True
    report = msg["result"]
    assert report["version"] == VERSION
    found = _by_id(report)
    assert set(found) >= {
        "auth_providers",
        "auth_admin_mfa",
        "http_transport",
        "http_trusted_proxies",
        "http_ip_ban",
        "yaml_plaintext_secrets",
    }
    for finding in report["findings"]:
        assert finding["status"] in {"pass", "warning", "fail", "info", "skipped"}
    # The test harness uses the homeassistant provider only and an admin without MFA.
    assert found["auth_providers"]["status"] == "pass"
    assert found["auth_admin_mfa"]["status"] == "warning"
    # The noun follows the count, no "(s)" (6.2.6).
    title = found["auth_admin_mfa"]["title"]
    count = int(title.split()[0])
    assert title == f"{count} administrator{'' if count == 1 else 's'} without two-factor authentication"
    assert "(s)" not in repr(report["findings"])


async def test_trusted_proxies_classification(hass: HomeAssistant) -> None:
    hass.http = SimpleNamespace(trusted_proxies=[ip_network("0.0.0.0/0")], app={})
    assert (await audit._check_trusted_proxies(hass))[0].status == "fail"
    hass.http = SimpleNamespace(trusted_proxies=[ip_network("8.0.0.0/8")], app={})
    assert (await audit._check_trusted_proxies(hass))[0].status == "warning"
    hass.http = SimpleNamespace(trusted_proxies=[ip_network("172.30.33.0/24")], app={})
    assert (await audit._check_trusted_proxies(hass))[0].status == "pass"


async def test_narrow_public_proxy_is_described_honestly(hass: HomeAssistant) -> None:
    hass.http = SimpleNamespace(trusted_proxies=[ip_network("8.8.8.8/32")], app={})
    finding = (await audit._check_trusted_proxies(hass))[0]
    assert finding.status == "pass"
    assert "private" not in finding.title.lower()
    assert finding.evidence["trusted_proxies"] == ["8.8.8.8/32"]


async def test_ws_audit_rejects_unloaded_integration(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/audit"})
    msg = await client.receive_json()
    assert msg["success"] is False
    assert msg["error"]["code"] == "unavailable"


async def test_ws_discards_pending_audit_after_unload(hass: HomeAssistant, hass_ws_client, monkeypatch) -> None:
    entry = await _setup(hass)
    started, resume = asyncio.Event(), asyncio.Event()

    async def delayed(_hass):
        started.set()
        await resume.wait()
        return {"findings": [{"title": "Synthetic private audit"}]}

    monkeypatch.setattr(auditor_ws, "async_run_audit", delayed)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/audit"})
    await started.wait()
    assert await hass.config_entries.async_unload(entry.entry_id)
    resume.set()
    msg = await client.receive_json()
    assert msg["success"] is False
    assert msg["error"]["code"] == "unavailable"
    assert "Synthetic private audit" not in repr(msg)


async def test_ws_discards_pending_audit_after_admin_loss(hass: HomeAssistant, hass_ws_client, hass_admin_user, monkeypatch) -> None:
    await _setup(hass)
    started, resume = asyncio.Event(), asyncio.Event()

    async def delayed(_hass):
        started.set()
        await resume.wait()
        return {"findings": [{"title": "Synthetic private audit"}]}

    monkeypatch.setattr(auditor_ws, "async_run_audit", delayed)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/audit"})
    await started.wait()
    original = hass_admin_user.groups
    try:
        hass_admin_user.groups = []
        hass_admin_user.invalidate_cache()
        resume.set()
        msg = await client.receive_json()
        assert msg["success"] is False
        assert msg["error"]["code"] == "unauthorized"
        assert "Synthetic private audit" not in repr(msg)
    finally:
        hass_admin_user.groups = original
        hass_admin_user.invalidate_cache()


async def test_transport_classification(hass: HomeAssistant, monkeypatch) -> None:
    hass.config.api = SimpleNamespace(use_ssl=False)
    hass.config.external_url = "http://my-home.example.com:8123"
    assert (await audit._check_transport(hass))[0].status == "fail"
    hass.config.external_url = "https://my-home.example.com"
    assert (await audit._check_transport(hass))[0].status == "info"
    hass.config.external_url = "http://192.168.1.10:8123"
    assert (await audit._check_transport(hass))[0].status == "info"
    hass.config.external_url = None
    monkeypatch.setattr(audit, "_remote_ui_url", lambda _hass: "https://abc.ui.nabu.casa")
    result = (await audit._check_transport(hass))[0]
    assert result.status == "pass" and result.evidence["cloud_remote_ui"] is True


async def test_ip_ban_threshold_and_exposure(hass: HomeAssistant, monkeypatch) -> None:
    from homeassistant.components.http.ban import KEY_BAN_MANAGER, KEY_LOGIN_THRESHOLD

    manager = SimpleNamespace(ip_bans_lookup={"1.2.3.4": object()})
    hass.config.external_url = None
    monkeypatch.setattr(audit, "_remote_ui_url", lambda _hass: None)
    hass.http = SimpleNamespace(app={KEY_BAN_MANAGER: manager, KEY_LOGIN_THRESHOLD: -1})
    assert (await audit._check_ip_ban(hass))[0].status == "info"
    monkeypatch.setattr(audit, "_remote_ui_url", lambda _hass: "https://abc.ui.nabu.casa")
    assert (await audit._check_ip_ban(hass))[0].status == "warning"
    hass.http = SimpleNamespace(app={KEY_BAN_MANAGER: manager, KEY_LOGIN_THRESHOLD: 5})
    ok = (await audit._check_ip_ban(hass))[0]
    assert ok.status == "pass" and ok.evidence["banned_ips"] == 1
    assert ok.detail.startswith("An address is banned after 5 failed login attempts.")
    hass.http = SimpleNamespace(app={KEY_BAN_MANAGER: manager, KEY_LOGIN_THRESHOLD: 1})
    assert (await audit._check_ip_ban(hass))[0].detail.startswith("An address is banned after 1 failed login attempt.")


async def test_plaintext_secret_scan_never_returns_values(hass: HomeAssistant, tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "homeassistant:\n"
        "  name: Home\n"
        "notify:\n"
        "  - platform: smtp\n"
        "    password: hunter2-CANARY\n"
        "    username: me\n"
        "sensor:\n"
        "  - platform: rest\n"
        "    api_key: !secret rest_key\n"
        "    token: \"{{ states('input_text.t') }}\"\n"
        "# password: commented-CANARY\n",
        encoding="utf-8",
    )
    (tmp_path / "secrets.yaml").write_text("rest_key: secret-CANARY\n", encoding="utf-8")
    (tmp_path / "packages").mkdir()
    (tmp_path / "packages" / "mqtt.yaml").write_text("mqtt_password: plain-CANARY\n", encoding="utf-8")
    (tmp_path / ".storage").mkdir()
    (tmp_path / ".storage" / "x.yaml").write_text("password: hidden-CANARY\n", encoding="utf-8")
    result = audit._scan_plaintext_secrets(str(tmp_path))
    assert result["total"] == 2
    assert {(m["file"], m["key"]) for m in result["matches"]} == {
        ("configuration.yaml", "password"),
        ("packages/mqtt.yaml", "mqtt_password"),
    }
    assert "CANARY" not in repr(result)


async def test_plaintext_secret_scan_does_not_pass_when_file_limit_truncates(hass: HomeAssistant, tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "a.yaml").write_text("sensor: []\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("sensor: []\n", encoding="utf-8")
    monkeypatch.setattr(audit, "SCAN_MAX_FILES", 1)
    result = audit._scan_plaintext_secrets(str(tmp_path))
    assert result["truncated"] is True
    assert result["complete"] is False
    async def executor(func, *args):
        return func(*args)

    fake_hass = SimpleNamespace(config=SimpleNamespace(config_dir=str(tmp_path)), async_add_executor_job=executor)
    finding = (await audit._check_plaintext_secrets(fake_hass))[0]
    assert finding.status == "skipped"
    assert "incomplete" in finding.detail.lower()
    # Plain words: the right noun for the count and no raw True/False (6.2.6).
    assert finding.detail == "Scan incomplete: 1 file checked, 0 skipped; the scan limit was reached."


async def test_repairs_created_and_cleared(hass: HomeAssistant, monkeypatch) -> None:
    async def source(_hass, _user):
        return {"instance": "synthetic-instance"}
    monkeypatch.setattr("custom_components.ha_config_auditor.async_report_source", source)
    report = {
        "findings": [
            {"id": "http_transport", "status": "fail", "title": "External URL uses plain HTTP", "detail": "d", "fix": "f"},
            {"id": "auth_admin_mfa", "status": "warning", "title": "MFA", "detail": "d", "fix": None},
            {"id": "http_ip_ban", "status": "pass", "title": "ok", "detail": "d", "fix": None},
        ]
    }

    async def fake_audit(_hass):
        return report

    monkeypatch.setattr("custom_components.ha_config_auditor.async_run_audit", fake_audit)
    entry = await _setup(hass, {CONF_CREATE_REPAIRS: True})
    await hass.async_block_till_done()
    registry = ir.async_get(hass)
    issues = {issue_id for (domain, issue_id) in registry.issues if domain == DOMAIN}
    assert issues == {"finding_http_transport", "finding_auth_admin_mfa"}
    assert registry.async_get_issue(DOMAIN, "finding_http_transport").severity == ir.IssueSeverity.ERROR

    hass.config_entries.async_update_entry(entry, options={CONF_CREATE_REPAIRS: False})
    await hass.async_block_till_done()
    assert not {issue_id for (domain, issue_id) in registry.issues if domain == DOMAIN}


async def test_broken_check_is_reported_as_skipped(hass: HomeAssistant, monkeypatch) -> None:
    async def boom(_hass):
        raise RuntimeError("secret-CANARY")

    monkeypatch.setattr(audit, "CHECKS", (("auth_providers", boom),))
    report = await audit.async_run_audit(hass)
    assert "CANARY" not in repr(report)
    assert report["findings"] == [
        {
            "id": "auth_providers",
            "status": "skipped",
            "title": "Check could not run",
            "detail": "RuntimeError; check did not complete.",
            "fix": None,
            "category": "security",
            "evidence": {},
        }
    ]


async def test_upgrade_updates_only_the_owned_resource(hass: HomeAssistant) -> None:
    """Lovelace storage reports the type as "type"; ownership must still match."""
    from custom_components.ha_config_auditor import frontend as ca_frontend

    entry = await _setup(hass)
    resources = hass.data["lovelace"].resources
    (item,) = list(resources.async_items())
    old_url = item["url"].split("?", 1)[0] + "?v=6.1.3"
    await resources.async_update_item(item["id"], {"res_type": "module", "url": old_url})
    await ca_frontend._resource_store(hass).async_save({"id": item["id"], "url": old_url})
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    (updated,) = list(resources.async_items())
    assert updated["id"] == item["id"]
    assert updated["url"] == ca_frontend.versioned_card_url()


async def test_upgrade_from_613_adopts_its_resource(hass: HomeAssistant) -> None:
    """6.1.3 created the resource without an ownership record."""
    from custom_components.ha_config_auditor import frontend as ca_frontend

    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data["lovelace"].resources
    await resources.async_load()
    resources.loaded = True
    legacy = await resources.async_create_item(
        {"res_type": "module", "url": ca_frontend.CARD_URL + "?v=6.1.3"}
    )
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    (item,) = list(resources.async_items())
    assert item["id"] == legacy["id"]
    assert item["url"] == ca_frontend.versioned_card_url()
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert list(resources.async_items()) == []


async def test_entities_have_values_after_install_without_repairs(hass: HomeAssistant, monkeypatch) -> None:
    """Default options: the startup audit fills the entities, creates no issues,
    and the entity IDs are the documented English ones in a Polish installation."""
    async def source(_hass, _user):
        return {"instance": "synthetic-instance"}
    monkeypatch.setattr("custom_components.ha_config_auditor.async_report_source", source)
    report = {
        "generated_at": "2026-12-06T08:00:00+00:00",
        "findings": [
            {"id": "http_transport", "status": "fail", "title": "t", "detail": "d", "fix": "f"},
            {"id": "auth_admin_mfa", "status": "warning", "title": "t", "detail": "d", "fix": None},
            {"id": "http_ip_ban", "status": "pass", "title": "t", "detail": "d", "fix": None},
        ],
    }

    async def fake_audit(_hass):
        return report

    monkeypatch.setattr("custom_components.ha_config_auditor.async_run_audit", fake_audit)
    hass.config.language = "pl"
    await _setup(hass)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.config_auditor_errors").state == "1"
    assert hass.states.get("sensor.config_auditor_warnings").state == "1"
    assert hass.states.get("sensor.config_auditor_not_checked").state == "0"
    assert hass.states.get("sensor.config_auditor_last_audit").state == "2026-12-06T08:00:00+00:00"
    assert hass.states.get("binary_sensor.config_auditor_problem").state == "on"
    assert hass.states.get("button.config_auditor_run_audit") is not None
    registry = ir.async_get(hass)
    assert not {issue_id for (domain, issue_id) in registry.issues if domain == DOMAIN}


async def test_start_listener_lifecycle_and_periodic_audit(hass: HomeAssistant, monkeypatch, caplog) -> None:
    """Startup fires once; unload is safe before and after the event."""
    from datetime import timedelta
    from unittest.mock import AsyncMock
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    import custom_components.ha_config_auditor as integration

    refresh = AsyncMock(return_value={"findings": [], "generated_at": "2026-12-08T00:00:00+00:00"})
    monkeypatch.setattr(integration, "async_run_audit", refresh)
    monkeypatch.setattr(integration, "async_report_source", AsyncMock(return_value={"instance": "test"}))
    callbacks = []
    def track(_hass, action, interval):
        assert interval == timedelta(hours=12)
        callbacks.append(action)
        return lambda: None
    monkeypatch.setattr(integration, "async_track_time_interval", track)
    from homeassistant.core import CoreState
    hass.state = CoreState.starting
    entry = await _setup(hass)
    assert refresh.await_count == 0
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert refresh.await_count == 0
    assert await hass.config_entries.async_setup(entry.entry_id)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    await asyncio.sleep(0)
    assert refresh.await_count == 1
    await callbacks[-1](None)
    assert refresh.await_count == 2
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.state = CoreState.running
    assert "Unable to remove unknown job listener" not in caplog.text


async def test_household_member_sees_no_details_in_repairs(
        hass: HomeAssistant, hass_ws_client, hass_read_only_access_token, hass_admin_user, monkeypatch) -> None:
    """repairs/list_issues needs no administrator: the issues carry no names, paths, keys or addresses."""
    assert await async_setup_component(hass, "repairs", {})
    secret_file, secret_key, admin_name, proxy = "packages/cameras.yaml", "rtsp_password_x", "Zażółć Administrator", "203.0.113.0/16"
    report = {"findings": [
        {"id": "auth_admin_mfa", "status": "warning", "title": "1 administrator without two-factor authentication",
         "detail": f"Administrators without MFA: {admin_name}.", "fix": "f",
         "evidence": {"without_mfa": [admin_name]}},
        {"id": "yaml_plaintext_secrets", "status": "warning", "title": "2 secret-looking values written directly in YAML",
         "detail": f"Found in {secret_file}:12 ({secret_key}).", "fix": "f",
         "evidence": {"total": 2, "matches": [{"file": secret_file, "line": 12, "key": secret_key}]}},
        {"id": "http_trusted_proxies", "status": "warning", "title": "Large public networks are trusted as proxies",
         "detail": f"trusted_proxies includes {proxy}.", "fix": "f", "evidence": {"trusted_proxies": [proxy]}},
        {"id": "http_transport", "status": "fail", "title": "External URL uses plain HTTP", "detail": "d", "fix": "f"},
    ]}

    async def fake_audit(_hass):
        return report

    async def source(_hass, _user):
        return {"instance": "synthetic-instance"}

    monkeypatch.setattr("custom_components.ha_config_auditor.async_report_source", source)
    monkeypatch.setattr("custom_components.ha_config_auditor.async_run_audit", fake_audit)
    await _setup(hass, {CONF_CREATE_REPAIRS: True})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "repairs/list_issues"})
    response = await client.receive_json()
    assert response["success"], response
    issues = [issue for issue in response["result"]["issues"] if issue["domain"] == DOMAIN]
    assert {issue["issue_id"] for issue in issues} == {
        "finding_auth_admin_mfa", "finding_yaml_plaintext_secrets", "finding_http_trusted_proxies", "finding_http_transport"}
    blob = repr(issues)
    for leak in (admin_name, "Administrators without MFA", secret_file, secret_key, proxy, "203.0.113", "Found in"):
        assert leak not in blob
    by_id = {issue["issue_id"]: issue for issue in issues}
    assert by_id["finding_auth_admin_mfa"]["translation_key"] == "finding_auth_admin_mfa"
    assert by_id["finding_auth_admin_mfa"]["translation_placeholders"] == {"count": "1"}
    assert by_id["finding_yaml_plaintext_secrets"]["translation_placeholders"] == {"count": "2"}
    assert not by_id["finding_http_transport"]["translation_placeholders"]


async def test_issues_of_earlier_versions_are_replaced_at_the_next_audit(hass: HomeAssistant, monkeypatch) -> None:
    ir.async_create_issue(
        hass, DOMAIN, "finding_auth_admin_mfa", is_fixable=False, severity=ir.IssueSeverity.WARNING,
        translation_key="finding",
        translation_placeholders={"title": "t", "detail": "Administrators without MFA: Anna.", "fix": "f"})

    async def fake_audit(_hass):
        return {"findings": [{"id": "auth_admin_mfa", "status": "warning", "title": "t", "detail": "Anna",
                              "evidence": {"without_mfa": ["Anna"]}}]}

    async def source(_hass, _user):
        return {"instance": "synthetic-instance"}

    monkeypatch.setattr("custom_components.ha_config_auditor.async_report_source", source)
    monkeypatch.setattr("custom_components.ha_config_auditor.async_run_audit", fake_audit)
    await _setup(hass, {CONF_CREATE_REPAIRS: True})
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "finding_auth_admin_mfa")
    assert issue.translation_key == "finding_auth_admin_mfa"
    assert "Anna" not in repr(issue.translation_placeholders)
