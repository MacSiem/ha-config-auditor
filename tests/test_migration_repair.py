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
                         [("ha_config_auditor", "finding_http_ip_ban", False, "finding")])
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

    def test_translations_keep_findings_and_drop_the_resource_repair(self):
        for language in ("en", "pl"):
            data = json.loads((INTEGRATION / "translations" / f"{language}.json").read_text(encoding="utf-8"))
            # 6.2.6: a finding without a fix points to the panel, and a
            # repeatedly failing audit asks the user to act.
            self.assertEqual(set(data["issues"]), {"finding", "finding_no_fix", "audit_failed"}, language)
            for key in ("finding", "finding_no_fix"):
                self.assertIn("{detail}", data["issues"][key]["description"])
            self.assertIn("{fix}", data["issues"]["finding"]["description"])
            self.assertNotIn("{fix}", data["issues"]["finding_no_fix"]["description"])
            for issue in data["issues"].values():
                # Cause in words plus what to do, in both languages.
                self.assertRegex(issue["description"], "What to do:|Co zrobić:")

    def test_polish_texts_use_home_assistant_menu_names(self):
        # Home Assistant's Polish UI calls Repairs "Problemy" under System.
        text = (INTEGRATION / "translations" / "pl.json").read_text(encoding="utf-8")
        data = json.loads(text)
        path = "Ustawienia → System → Problemy"
        self.assertIn(path, data["options"]["step"]["init"]["data"]["create_repairs"])
        for key in ("finding", "finding_no_fix"):
            self.assertIn(path, data["issues"][key]["description"])
        self.assertNotIn("Naprawy", text)
        self.assertNotIn("Urządzenia i usługi", text)

    def test_english_texts_use_home_assistant_menu_path(self):
        # Repairs sits under System in Home Assistant's Settings.
        text = (INTEGRATION / "translations" / "en.json").read_text(encoding="utf-8")
        data = json.loads(text)
        path = "Settings → System → Repairs"
        self.assertIn(path, data["options"]["step"]["init"]["data"]["create_repairs"])
        for key in ("finding", "finding_no_fix"):
            self.assertIn(path, data["issues"][key]["description"])
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for source in (text, readme):
            self.assertNotRegex(source, r"Settings\s*→\s*Repairs")
        self.assertEqual(len(re.findall(r"Settings\s*→\s*System\s*→\s*Repairs", readme)), 3)


if __name__ == "__main__":
    unittest.main()
