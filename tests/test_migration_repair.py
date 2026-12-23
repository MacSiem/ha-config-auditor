"""6.2.2: no resource repair. Findings keep their (informational) issues."""
import importlib.util
import json
import re
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "ha_config_auditor"
PKG = "ca_repair_test"


class ConfirmRepairFlow:
    pass


class RepairTest(unittest.IsolatedAsyncioTestCase):
    def load(self, created, deleted, registry_issues):
        modules = {name: types.ModuleType(name) for name in (
            "homeassistant", "homeassistant.components", "homeassistant.components.repairs",
            "homeassistant.core", "homeassistant.helpers", "homeassistant.helpers.issue_registry",
            PKG, f"{PKG}.audit",
        )}
        modules[PKG].__path__ = [str(INTEGRATION)]
        modules["homeassistant.components.repairs"].ConfirmRepairFlow = ConfirmRepairFlow
        modules["homeassistant.core"].HomeAssistant = object
        registry = modules["homeassistant.helpers.issue_registry"]
        registry.IssueSeverity = types.SimpleNamespace(ERROR="error", WARNING="warning")
        registry.async_create_issue = lambda hass, domain, issue_id, **kw: created.append((domain, issue_id, kw))
        registry.async_delete_issue = lambda hass, domain, issue_id: deleted.append((domain, issue_id))
        registry.async_get = lambda hass: types.SimpleNamespace(issues=registry_issues)
        modules["homeassistant.helpers"].issue_registry = registry
        modules[f"{PKG}.audit"].STATUS_FAIL, modules[f"{PKG}.audit"].STATUS_WARNING = "fail", "warning"
        p = patch.dict(sys.modules, modules)
        p.start()
        self.addCleanup(p.stop)
        spec = importlib.util.spec_from_file_location(f"{PKG}.repairs", INTEGRATION / "repairs.py")
        repair = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(repair)
        return repair

    async def test_findings_keep_their_issues_and_the_resource_flow_is_gone(self):
        created, deleted = [], []
        stale = {("ha_config_auditor", "finding_old"): None, ("ha_config_auditor", "legacy_card_resource"): None}
        repair = self.load(created, deleted, stale)
        self.assertFalse(hasattr(repair, "LegacyCardResourceFlow"))
        report = {"findings": [{"id": "http_ip_ban", "status": "fail", "title": "t", "detail": "d", "fix": "f"},
                               {"id": "x", "status": "pass", "title": "t", "detail": "d"}]}
        self.assertEqual(repair.async_sync_issues(None, report), 1)
        self.assertEqual([(d, i, kw["is_fixable"], kw["translation_key"]) for d, i, kw in created],
                         [("ha_config_auditor", "finding_http_ip_ban", False, "finding_http_ip_ban")])
        self.assertEqual(deleted, [("ha_config_auditor", "finding_old")], "only findings are cleared here")
        # A fixable issue left by an earlier version only closes; nothing else runs.
        self.assertIsInstance(await repair.async_create_fix_flow(None, "legacy_card_resource", None), ConfirmRepairFlow)
        source = (INTEGRATION / "repairs.py").read_text(encoding="utf-8")
        self.assertNotIn("frontend", source)

    async def test_partial_report_keeps_unchecked_existing_issues(self):
        created, deleted = [], []
        stale = {("ha_config_auditor", "finding_old"): None}
        repair = self.load(created, deleted, stale)
        repair.async_sync_issues(None, {"findings": [
            {"id": "unavailable", "status": "skipped", "title": "t", "detail": "d"}]})
        self.assertEqual(deleted, [])

    async def test_partial_report_clears_explicitly_resolved_findings(self):
        created, deleted = [], []
        stale = {("ha_config_auditor", "finding_old"): None,
                 ("ha_config_auditor", "finding_other"): None}
        repair = self.load(created, deleted, stale)
        repair.async_sync_issues(None, {"findings": [
            {"id": "old", "status": "pass", "title": "t", "detail": "d"},
            {"id": "unavailable", "status": "skipped", "title": "t", "detail": "d"}]})
        self.assertEqual(deleted, [("ha_config_auditor", "finding_old")])

    def test_translations_have_general_texts_per_check(self):
        known = {"auth_legacy_api_password", "auth_trusted_networks", "auth_admin_mfa", "http_transport",
                 "http_trusted_proxies", "http_ip_ban", "yaml_plaintext_secrets", "generic"}
        for language in ("en", "pl"):
            data = json.loads((INTEGRATION / "translations" / f"{language}.json").read_text(encoding="utf-8"))
            self.assertEqual(set(data["issues"]), {f"finding_{k}" for k in known} | {"audit_failed", "recovery_unreadable"}, language)
            for key, issue in data["issues"].items():
                if "fix_flow" in issue:  # closed with a button; the text is in its only step
                    issue = {**issue, **issue["fix_flow"]["step"]["confirm"]}
                self.assertRegex(issue["description"], "What to do:|Co zrobić:")
                self.assertNotIn("{detail}", issue["description"])
                self.assertNotIn("{fix}", issue["description"])
                self.assertNotIn("{title}", issue["title"])
                if key not in ("finding_auth_admin_mfa", "finding_yaml_plaintext_secrets", "audit_failed"):
                    self.assertNotIn("{", issue["description"], key)
            for key in ("finding_auth_admin_mfa", "finding_yaml_plaintext_secrets"):
                self.assertIn("{count}", data["issues"][key]["description"])

    async def test_issue_placeholders_never_carry_details(self):
        created, deleted = [], []
        repair = self.load(created, deleted, {})
        secret = "automations.yaml:12 (api_key)"
        report = {"findings": [
            {"id": "auth_admin_mfa", "status": "warning", "title": "t", "detail": "Administrators without MFA: Anna, Bob.",
             "fix": "f", "evidence": {"without_mfa": ["Anna", "Bob"]}},
            {"id": "yaml_plaintext_secrets", "status": "warning", "title": "t", "detail": "Found in " + secret,
             "fix": "f", "evidence": {"total": 3, "matches": [{"file": "automations.yaml", "line": 12, "key": "api_key"}]}},
            {"id": "http_trusted_proxies", "status": "fail", "title": "t", "detail": "trusted_proxies contains 0.0.0.0/0",
             "fix": "f", "evidence": {"trusted_proxies": ["0.0.0.0/0"]}},
            {"id": "some_future_check", "status": "warning", "title": "Names: Anna", "detail": "d"}]}
        repair.async_sync_issues(None, report)
        by_id = {i: kw for _, i, kw in created}
        self.assertEqual(by_id["finding_auth_admin_mfa"]["translation_placeholders"], {"count": "2"})
        self.assertEqual(by_id["finding_yaml_plaintext_secrets"]["translation_placeholders"], {"count": "3"})
        self.assertIsNone(by_id["finding_http_trusted_proxies"]["translation_placeholders"])
        self.assertEqual(by_id["finding_some_future_check"]["translation_key"], "finding_generic")
        blob = json.dumps([kw for _, _, kw in created])
        for leak in ("Anna", "Bob", "automations.yaml", "api_key", "0.0.0.0", "Found in"):
            self.assertNotIn(leak, blob)

    async def test_issues_of_earlier_versions_are_replaced(self):
        created, deleted = [], []
        old = types.SimpleNamespace(translation_key="finding")
        old2 = types.SimpleNamespace(translation_key="finding_no_fix")
        new = types.SimpleNamespace(translation_key="finding_http_ip_ban")
        issues = {("ha_config_auditor", "finding_auth_admin_mfa"): old,
                  ("ha_config_auditor", "finding_http_transport"): old2,
                  ("ha_config_auditor", "finding_http_ip_ban"): new,
                  ("other", "finding_x"): old}
        repair = self.load(created, deleted, issues)
        repair.async_sync_issues(None, {"findings": [{"id": "http_ip_ban", "status": "warning", "title": "t", "detail": "d"}]})
        self.assertEqual(sorted({i for _, i in deleted}), ["finding_auth_admin_mfa", "finding_http_transport"])

    def test_polish_texts_use_home_assistant_menu_names(self):
        # Home Assistant's Polish UI calls Repairs "Problemy" under System.
        text = (INTEGRATION / "translations" / "pl.json").read_text(encoding="utf-8")
        data = json.loads(text)
        path = "Ustawienia → System → Problemy"
        self.assertIn(path, data["options"]["step"]["init"]["data"]["create_repairs"])
        for key in data["issues"]:
            if key == "recovery_unreadable":  # sends to the options instead
                self.assertIn("Ustawienia → Urządzenia oraz usługi", data["issues"][key]["fix_flow"]["step"]["confirm"]["description"])
            elif key != "audit_failed":
                self.assertIn(path, data["issues"][key]["description"])
        self.assertNotIn("Naprawy", text)
        self.assertNotIn("Urządzenia i usługi", text)

    def test_english_texts_use_home_assistant_menu_path(self):
        # Repairs sits under System in Home Assistant's Settings.
        text = (INTEGRATION / "translations" / "en.json").read_text(encoding="utf-8")
        data = json.loads(text)
        path = "Settings → System → Repairs"
        self.assertIn(path, data["options"]["step"]["init"]["data"]["create_repairs"])
        for key in data["issues"]:
            if key == "recovery_unreadable":  # sends to the options instead
                self.assertIn("Settings → Devices & services", data["issues"][key]["fix_flow"]["step"]["confirm"]["description"])
            elif key != "audit_failed":
                self.assertIn(path, data["issues"][key]["description"])
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for source in (text, readme):
            self.assertNotRegex(source, r"Settings\s*→\s*Repairs")
        self.assertEqual(len(re.findall(r"Settings\s*→\s*System\s*→\s*Repairs", readme)), 4)  # the fourth: a damaged reports file (6.2.7)


if __name__ == "__main__":
    unittest.main()
