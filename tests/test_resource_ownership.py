"""Synthetic Lovelace resource ownership checks; no HA runtime required."""
import asyncio
import copy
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
    async def async_update_item(self, item_id, data):
        next(x for x in self.items if x["id"] == item_id).update(data)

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
        storage = ModuleType('homeassistant.helpers.storage')
        class Store:
            def __init__(self, hass, version, key): self.hass = hass
            async def async_load(self): return copy.deepcopy(self.hass.persist.get('record'))
            async def async_save(self, record):
                if self.hass.fail_save: raise OSError('synthetic')
                self.hass.persist['record'] = copy.deepcopy(record)
            async def async_remove(self): self.hass.persist.pop('record', None)
        storage.Store = Store
        modules = {storage.__name__:storage, name:pkg, components.__name__:components, frontend.__name__:frontend, panel.__name__:panel, http.__name__:http, core.__name__:core}
        p = patch.dict(sys.modules, modules); p.start(); self.addCleanup(p.stop)
        spec = importlib.util.spec_from_file_location(name+'.frontend', ROOT/'frontend.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        resources = Resources(items); hass = SimpleNamespace(data={'lovelace': SimpleNamespace(resources=resources)}, persist={}, fail_save=False)
        return module, hass, resources

    async def test_resource_from_earlier_version_is_adopted_and_updated(self):
        mod,hass,r = self.fixture([])
        r.items.append({'id':'legacy','url':mod.CARD_URL+'?v=6.1.3','type':'module'})
        r.items.append({'id':'legacy2','url':mod.CARD_URL+'?v=6.1.2','type':'module'})
        self.assertEqual('resource', await mod.async_register_card(hass))
        self.assertEqual(mod.versioned_card_url(), r.items[0]['url'])
        self.assertEqual(['legacy2'], r.deleted)
        await mod.async_unregister_card(hass)
        self.assertEqual(['legacy2','legacy'], r.deleted)

    async def test_resource_changed_after_adoption_is_preserved(self):
        mod,hass,r = self.fixture([])
        r.items.append({'id':'legacy','url':mod.CARD_URL+'?v=6.1.3','type':'module'})
        await mod.async_register_card(hass)
        r.items[0]['url'] = mod.CARD_URL + '?v=mine'
        self.assertEqual('existing_resource', await mod.async_register_card(hass))
        # 6.2.1: a resource on the integration's own path keeps its ID and gets
        # the current ?v= at start-up; it is never duplicated or replaced.
        self.assertEqual([('legacy', mod.versioned_card_url())], [(x['id'], x['url']) for x in r.items])
        self.assertEqual([], r.deleted)

    async def test_created_resource_is_removed_only_if_unchanged(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                mod,hass,r = self.fixture([])
                await mod.async_register_card(hass)
                if changed: r.items[0]['url'] += '&user=changed'
                await mod.async_unregister_card(hass)
                self.assertEqual([] if changed else ['created'],r.deleted)

    async def test_restart_reload_upgrade_and_removal_keep_identity(self):
        mod,hass,r = self.fixture([])
        await mod.async_register_card(hass)
        item = r.items[0]; old_id = item['id']; old_url = item['url']
        hass.data = {'lovelace': SimpleNamespace(resources=r)}  # HA restart
        mod.versioned_card_url = lambda: mod.CARD_URL + '?v=next'
        self.assertEqual('resource', await mod.async_register_card(hass))
        self.assertEqual([(old_id, mod.CARD_URL + '?v=next')], [(x['id'], x['url']) for x in r.items])
        await mod.async_register_card(hass)  # integration reload
        self.assertEqual(1, len(r.items)); self.assertNotEqual(old_url, r.items[0]['url'])
        hass.data = {'lovelace': SimpleNamespace(resources=r)}
        await mod.async_unregister_card(hass)
        self.assertEqual([old_id], r.deleted); self.assertEqual({}, hass.persist)

    async def test_changed_owned_url_and_foreign_resource_are_preserved(self):
        mod,hass,r = self.fixture([]); await mod.async_register_card(hass)
        r.items[0]['url'] = mod.CARD_URL + '?user=changed'
        hass.data = {'lovelace': SimpleNamespace(resources=r)}
        self.assertEqual('existing_resource', await mod.async_register_card(hass))
        self.assertEqual([('created', mod.versioned_card_url())], [(x['id'], x['url']) for x in r.items])
        mod,hass,r = self.fixture([{'id':'foreign','url':'/hacsfiles/x/ha-config-auditor.js','res_type':'module'}])
        # Another copy of the card is a resource: nothing is added next to it
        # and the repair is opened instead (6.2.1).
        self.assertEqual('migration_required', await mod.async_register_card(hass))
        self.assertEqual(1, len(r.items))
        await mod.async_unregister_card(hass); self.assertEqual([], r.deleted)

    async def test_save_failure_never_claims_resource_or_mutates_upgrade(self):
        mod,hass,r = self.fixture([]); hass.fail_save = True
        await mod.async_register_card(hass); self.assertEqual({}, hass.persist)
        # The next successful start adopts the resource at the integration's own
        # address, so removal still cleans it up.
        hass.fail_save = False; hass.data = {'lovelace': SimpleNamespace(resources=r)}
        await mod.async_register_card(hass); self.assertEqual('created', hass.persist['record']['id'])
        await mod.async_unregister_card(hass)
        self.assertEqual(['created'], r.deleted)
        mod,hass,r = self.fixture([]); await mod.async_register_card(hass)
        old = r.items[0]['url']; mod.versioned_card_url = lambda: mod.CARD_URL + '?v=next'
        hass.fail_save = True; await mod.async_register_card(hass)
        self.assertEqual(old,r.items[0]['url'])

    async def test_pending_upgrade_recovers_after_save_interruption(self):
        mod,hass,r = self.fixture([]); await mod.async_register_card(hass)
        old = r.items[0]['url']; new = mod.CARD_URL + '?v=next'
        hass.persist['record'] = {'id':'created','url':old,'pending_url':new}
        r.items[0]['url'] = new
        hass.data = {'lovelace': SimpleNamespace(resources=r)}
        mod.versioned_card_url = lambda: new
        await mod.async_register_card(hass)
        self.assertEqual({'id':'created','url':new},hass.persist['record'])
        await mod.async_unregister_card(hass); self.assertEqual(['created'],r.deleted)

    async def test_concurrent_registration_is_serialized(self):
        mod,hass,r = self.fixture([])
        await asyncio.gather(mod.async_register_card(hass), mod.async_register_card(hass))
        self.assertEqual(1,len(r.items)); self.assertEqual('created',hass.persist['record']['id'])

    async def test_changed_during_upgrade_journal_is_not_overwritten(self):
        mod,hass,r = self.fixture([]); await mod.async_register_card(hass)
        mod.versioned_card_url = lambda: mod.CARD_URL + '?v=next'
        store = mod._resource_store(hass); save = store.async_save
        async def change_after_save(record):
            await save(record)
            if 'pending_url' in record: r.items[0]['url'] = mod.CARD_URL + '?user=edit'
        store.async_save = change_after_save
        await mod.async_register_card(hass); await mod.async_unregister_card(hass)
        self.assertEqual(mod.CARD_URL + '?user=edit', r.items[0]['url']); self.assertEqual([],r.deleted)


class MigrationTests(unittest.IsolatedAsyncioTestCase):
    """6.2.1: the repair switches the HACS Dashboard resource in place."""
    fixture = OwnershipTests.fixture

    async def test_switch_keeps_the_resource_id_and_is_adopted(self):
        for url in ('/hacsfiles/ha-config-auditor/ha-config-auditor.js?hacstag=1',
                    '/local/community/ha-config-auditor/ha-config-auditor.js'):
            with self.subTest(url=url):
                mod,hass,r = self.fixture([{'id':'hacs','url':url,'type':'module'},
                                           {'id':'other','url':'/local/community/x/x.js','type':'module'}])
                self.assertEqual('migration_required', await mod.async_register_card(hass))
                self.assertEqual([url], mod.legacy_resource_urls(hass))
                self.assertEqual('switched', await mod.async_switch_legacy_resource(hass))
                self.assertEqual([('hacs', mod.versioned_card_url()), ('other', '/local/community/x/x.js')],
                                 [(x['id'], x['url']) for x in r.items])
                self.assertEqual({'id':'hacs','url':mod.versioned_card_url()}, hass.persist['record'])
                self.assertEqual([], r.deleted)

    async def test_duplicate_next_to_own_resource_is_removed(self):
        mod,hass,r = self.fixture([]); await mod.async_register_card(hass)
        r.items.append({'id':'hacs','url':'/hacsfiles/ha-config-auditor/ha-config-auditor.js','type':'module'})
        mod.versioned_card_url = lambda: mod.CARD_URL + '?v=next'
        self.assertEqual('migration_required', await mod.async_register_card(hass))
        self.assertEqual(mod.CARD_URL + '?v=next', r.items[0]['url'], '?v= bumped while a copy is listed')
        self.assertEqual({'id':'created','url':mod.CARD_URL + '?v=next'}, hass.persist['record'])
        self.assertEqual('switched', await mod.async_switch_legacy_resource(hass))
        self.assertEqual(['hacs'], r.deleted); self.assertEqual(['created'], [x['id'] for x in r.items])

    async def test_other_paths_are_left_to_the_administrator(self):
        for url in ('/local/ha-config-auditor.js', '/local/community/ha-config-auditor-fork/ha-config-auditor.js',
                    '/hacsfiles/ha-config-auditor/sub/ha-config-auditor.js'):
            with self.subTest(url=url):
                mod,hass,r = self.fixture([{'id':'manual','url':url,'type':'module'}])
                self.assertEqual('migration_required', await mod.async_switch_legacy_resource(hass))
                self.assertEqual([('manual', url)], [(x['id'], x['url']) for x in r.items])

    async def test_yaml_mode_needs_manual_change(self):
        mod,hass,r = self.fixture([{'id':'hacs','url':'/hacsfiles/ha-config-auditor/ha-config-auditor.js','type':'module'}])
        hass.data['lovelace'].mode = 'yaml'
        self.assertEqual('manual_required', await mod.async_switch_legacy_resource(hass))
        self.assertEqual('/hacsfiles/ha-config-auditor/ha-config-auditor.js', r.items[0]['url'])

    async def test_removal_drops_every_resource_on_own_path_only(self):
        mod,hass,r = self.fixture([{'id':'hacs','url':'/hacsfiles/ha-config-auditor/ha-config-auditor.js','type':'module'},
                                   {'id':'manual','url':'/ha_config_auditor/ha-config-auditor.js?v=mine','type':'module'},
                                   {'id':'other','url':'/local/community/x/x.js','type':'module'}])
        await mod.async_register_card(hass)
        await mod.async_remove_card_resources(hass)
        self.assertEqual(['hacs','other'], [x['id'] for x in r.items]); self.assertEqual({}, hass.persist)

    def test_switchable_paths_are_exact(self):
        mod,_,_ = self.fixture([])
        ok = ['/hacsfiles/ha-config-auditor/ha-config-auditor.js', '/hacsfiles/ha-config-auditor/ha-config-auditor.js?hacstag=1',
              '/local/community/ha-config-auditor/ha-config-auditor.js?v=6.2.0']
        no = ['/local/ha-config-auditor.js', '/hacsfiles/ha-config-auditor/ha-config-auditor.js.gz', mod.CARD_URL,
              '/hacsfiles/ha-config-auditor/other.js', 'https://example.invalid/hacsfiles/ha-config-auditor/ha-config-auditor.js']
        self.assertEqual([True]*len(ok), [mod.is_switchable_legacy(u) for u in ok])
        self.assertEqual([False]*len(no), [mod.is_switchable_legacy(u) for u in no])
