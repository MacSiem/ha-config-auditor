"""6.2.1: the resource repair changes nothing until the administrator submits it."""
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "ha_config_auditor"
PKG = "ca_repair_test"


class Flow:
    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}


class RepairTest(unittest.IsolatedAsyncioTestCase):
    def load(self, results, calls, deleted):
        modules = {name: types.ModuleType(name) for name in (
            "homeassistant", "homeassistant.components", "homeassistant.components.repairs",
            "homeassistant.core", "homeassistant.helpers", "homeassistant.helpers.issue_registry",
            "voluptuous", PKG, f"{PKG}.frontend", f"{PKG}.audit",
        )}
        modules[PKG].__path__ = [str(INTEGRATION)]
        modules["homeassistant.components.repairs"].RepairsFlow = Flow
        modules["homeassistant.core"].HomeAssistant = object
        registry = modules["homeassistant.helpers.issue_registry"]
        registry.async_delete_issue = lambda hass, domain, issue_id: deleted.append((domain, issue_id))
        modules["homeassistant.helpers"].issue_registry = registry
        modules["voluptuous"].Schema = lambda schema: schema
        modules[f"{PKG}.audit"].STATUS_FAIL, modules[f"{PKG}.audit"].STATUS_WARNING = "fail", "warning"

        async def switch(hass):
            calls.append(hass)
            return next(results)

        modules[f"{PKG}.frontend"].async_switch_legacy_resource = switch
        modules[f"{PKG}.frontend"].legacy_resource_urls = lambda hass: ["/hacsfiles/ha-config-auditor/ha-config-auditor.js"]
        p = patch.dict(sys.modules, modules)
        p.start()
        self.addCleanup(p.stop)
        spec = importlib.util.spec_from_file_location(f"{PKG}.repairs", INTEGRATION / "repairs.py")
        repair = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(repair)
        return repair

    async def test_repair_requires_confirm_and_checks_each_retry(self):
        calls, deleted = [], []
        repair = self.load(iter(["migration_required", "manual_required", "switched"]), calls, deleted)
        flow = await repair.async_create_fix_flow(None, "legacy_card_resource", None)
        flow.hass = object()
        form = await flow.async_step_init()
        self.assertEqual(form["type"], "form")
        self.assertEqual(form["step_id"], "confirm")
        self.assertEqual(form["description_placeholders"], {"resources": "/hacsfiles/ha-config-auditor/ha-config-auditor.js"})
        self.assertEqual(calls, [], "opening the repair changes nothing")
        self.assertEqual((await flow.async_step_confirm({}))["errors"]["base"], "legacy_resource_remains")
        self.assertEqual((await flow.async_step_confirm({}))["errors"]["base"], "resources_unavailable")
        self.assertEqual(deleted, [])
        self.assertEqual((await flow.async_step_confirm({}))["type"], "create_entry")
        self.assertEqual(len(calls), 3)
        self.assertEqual(deleted, [("ha_config_auditor", "legacy_card_resource")])

    def test_localized_repair_has_all_flow_messages(self):
        titles = {"en": "Switch the Config Auditor resource", "pl": "Przełącz zasób Config Auditor"}
        for language, title in titles.items():
            data = json.loads((INTEGRATION / "translations" / f"{language}.json").read_text(encoding="utf-8"))
            issue = data["issues"]["legacy_card_resource"]
            self.assertEqual(issue["title"], title)
            step = issue["fix_flow"]["step"]["confirm"]
            self.assertEqual(step["title"], title)
            self.assertIn("{resources}", step["description"])
            self.assertIn("HACS", step["description"])
            self.assertEqual(set(issue["fix_flow"]["error"]), {"legacy_resource_remains", "resources_unavailable"})
            self.assertIn("finding", data["issues"], "finding issues keep their text")


if __name__ == "__main__":
    unittest.main()
