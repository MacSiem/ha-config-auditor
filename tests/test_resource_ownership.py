"""Synthetic Lovelace resource ownership checks; no HA runtime required."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / 'custom_components/ha_config_auditor'

class Resources:
    loaded = True
    def __init__(self, items): self.items = items; self.deleted = []
    def async_items(self): return list(self.items)
    async def async_create_item(self, data):
        item = {'id': 'created', **data}; self.items.append(item); return item
    async def async_delete_item(self, item_id):
        self.deleted.append(item_id); self.items = [x for x in self.items if x['id'] != item_id]

class OwnershipTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self, items):
        name = 'ownership_fixture'; pkg = ModuleType(name); pkg.__path__ = [str(ROOT)]
        frontend = ModuleType('homeassistant.components.frontend')
        panel = ModuleType('homeassistant.components.panel_custom')
        components = ModuleType('homeassistant.components'); components.frontend = frontend; components.panel_custom = panel
        http = ModuleType('homeassistant.components.http'); http.StaticPathConfig = object
        core = ModuleType('homeassistant.core'); core.HomeAssistant = object
        modules = {name:pkg, components.__name__:components, frontend.__name__:frontend, panel.__name__:panel, http.__name__:http, core.__name__:core}
        p = patch.dict(sys.modules, modules); p.start(); self.addCleanup(p.stop)
        spec = importlib.util.spec_from_file_location(name+'.frontend', ROOT/'frontend.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        resources = Resources(items); hass = SimpleNamespace(data={'lovelace': SimpleNamespace(resources=resources)})
        return module, hass, resources

    async def test_preexisting_matching_resource_survives_registration_and_removal(self):
        mod,hass,r = self.fixture([])
        r.items.append({'id':'user','url':mod.CARD_URL+'?v=old','res_type':'module'})
        self.assertEqual('existing_resource', await mod.async_register_card(hass))
        await mod.async_unregister_card(hass)
        self.assertEqual([],r.deleted); self.assertEqual(mod.CARD_URL+'?v=old',r.items[0]['url'])

    async def test_created_resource_is_removed_only_if_unchanged(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                mod,hass,r = self.fixture([])
                await mod.async_register_card(hass)
                if changed: r.items[0]['url'] += '&user=changed'
                await mod.async_unregister_card(hass)
                self.assertEqual([] if changed else ['created'],r.deleted)
