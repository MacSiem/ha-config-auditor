"""Card source reconcile: the newer copy wins, one source, no repair, YAML never edited.

Matrix: {storage, YAML} x {only the Dashboard download (P), only the integration
(I), P+I same version, P newer, I newer} x {Dashboard download removed, updated,
downloaded again} x {integration removed with and without the download}, plus
the sidebar panel, which imports the same module as the dashboards.
"""
import asyncio
import copy
import importlib
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PLUGIN_DIR = ('www', 'community', 'ha-config-auditor')
HACS = '/hacsfiles/ha-config-auditor/ha-config-auditor.js'
COMMUNITY = '/local/community/ha-config-auditor/ha-config-auditor.js'
PACKAGE = 'ca_reconcile_test'


class Resources:
    """ResourceStorageCollection stand-in that notifies listeners like HA does (awaited, in the caller)."""

    def __init__(self):
        self.items, self.loaded, self.listeners, self.changes, self.deleted, self._next = [], True, [], 0, [], 0

    def async_items(self):
        return [dict(item) for item in self.items]

    def async_add_change_set_listener(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    async def _notify(self):
        self.changes += 1
        await asyncio.gather(*(listener([]) for listener in list(self.listeners)))

    async def async_create_item(self, data):
        self._next += 1
        item = {'id': f'new{self._next}', 'type': data['res_type'], 'url': data['url']}
        self.items.append(item)
        await self._notify()
        return dict(item)

    async def async_update_item(self, item_id, data):
        item = next(item for item in self.items if item['id'] == item_id)
        item.update({'url': data['url']})
        await self._notify()
        return dict(item)

    async def async_delete_item(self, item_id):
        self.deleted.append(item_id)
        self.items[:] = [item for item in self.items if item['id'] != item_id]
        await self._notify()


class Harness(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.urls, self.intervals, self.tasks, self.persist = set(), [], [], {}
        self.fail_save = False
        frontend = types.ModuleType('homeassistant.components.frontend')
        frontend.DATA_EXTRA_MODULE_URL = 'extra'
        frontend.DATA_PANELS = 'panels'
        frontend.add_extra_js_url = lambda hass, url: self.urls.add(url)
        frontend.remove_extra_js_url = lambda hass, url: self.urls.remove(url)
        frontend.async_remove_panel = lambda hass, path, **kwargs: hass.data['panels'].pop(path)
        panel_custom = types.ModuleType('homeassistant.components.panel_custom')

        async def register_panel(hass, frontend_url_path, module_url, **kwargs):
            panel = types.SimpleNamespace(config={'_panel_custom': {'name': kwargs['webcomponent_name'], 'module_url': module_url}})
            hass.data['panels'][frontend_url_path] = panel

        panel_custom.async_register_panel = register_panel
        components = types.ModuleType('homeassistant.components')
        components.frontend, components.panel_custom = frontend, panel_custom
        http = types.ModuleType('homeassistant.components.http')
        http.StaticPathConfig = object
        core = types.ModuleType('homeassistant.core')
        core.callback = lambda func: func
        core.HomeAssistant = object
        event = types.ModuleType('homeassistant.helpers.event')

        def track(hass, action, interval):
            self.intervals.append(action)
            return lambda: self.intervals.remove(action)

        event.async_track_time_interval = track
        storage = types.ModuleType('homeassistant.helpers.storage')
        test = self

        class Store:
            def __init__(self, hass, version, key):
                pass

            async def async_load(self):
                return copy.deepcopy(test.persist.get('record'))

            async def async_save(self, record):
                if test.fail_save:
                    raise OSError('synthetic')
                test.persist['record'] = copy.deepcopy(record)

            async def async_remove(self):
                test.persist.pop('record', None)

        storage.Store = Store
        helpers = types.ModuleType('homeassistant.helpers')
        helpers.event, helpers.storage = event, storage
        package = types.ModuleType(PACKAGE)
        package.__path__ = [str(Path(__file__).resolve().parents[1] / 'custom_components/ha_config_auditor')]
        modules = {'homeassistant': types.ModuleType('homeassistant'), 'homeassistant.components': components,
                   'homeassistant.components.frontend': frontend, 'homeassistant.components.panel_custom': panel_custom,
                   'homeassistant.components.http': http, 'homeassistant.core': core,
                   'homeassistant.helpers': helpers, 'homeassistant.helpers.event': event,
                   'homeassistant.helpers.storage': storage, PACKAGE: package}
        patcher = patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: [sys.modules.pop(k, None) for k in (f'{PACKAGE}.frontend', f'{PACKAGE}.const')])
        self.m = importlib.import_module(f'{PACKAGE}.frontend')
        self.m.RECONCILE_DELAY = 0
        self.own = self.m.versioned_card_url()
        self.version = tuple(int(x) for x in self.m.VERSION.split('.'))
        self.config_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.config_dir.cleanup)
        self.resources = Resources()

        async def executor(func, *args):
            return func(*args)

        def background(coro, name=None):
            task = asyncio.get_running_loop().create_task(coro)
            self.tasks.append(task)
            return task

        config = types.SimpleNamespace(components={'lovelace', 'hacs'},
                                       path=lambda *parts: os.path.join(self.config_dir.name, *parts))
        self.hass = types.SimpleNamespace(data={'lovelace': {'resources': self.resources}, 'extra': self.urls, 'panels': {}},
                                          config=config, async_add_executor_job=executor,
                                          async_create_background_task=background)
        self.receipt = self.m.new_receipt(self.hass)

    # Helpers -----------------------------------------------------------------
    def restart(self):
        """A Home Assistant restart: runtime data goes, storage and files stay."""
        self.hass.data = {'lovelace': {'resources': self.resources}, 'extra': self.urls, 'panels': {}}
        self.receipt = self.m.new_receipt(self.hass)

    def plugin(self, version):
        """Write (or with None remove) the Dashboard download, as HACS does."""
        path = os.path.join(self.config_dir.name, *PLUGIN_DIR, 'ha-config-auditor.js')
        if version is None:
            if os.path.exists(path):
                os.remove(path)
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text(f'/* HA Tools split — ha-config-auditor v{version} — single-tool standalone repo */\n(function(){{}})();\n')

    def ver(self, delta):
        major, minor, patch_ = self.version
        return f'{major}.{minor}.{patch_ + delta}' if patch_ + delta >= 0 else f'{major}.{minor - 1}.9'

    def res(self, *pairs):
        self.resources.items[:] = [{'id': item_id, 'type': 'module', 'url': url} for item_id, url in pairs]

    def urls_now(self):
        return [item['url'] for item in self.resources.items]

    def items_now(self):
        return [(item['id'], item['url']) for item in self.resources.items]

    async def settle(self):
        for _ in range(50):
            pending = [task for task in self.tasks if not task.done()]
            if not pending:
                await asyncio.sleep(0)
                if not [task for task in self.tasks if not task.done()]:
                    return
            await asyncio.gather(*pending, return_exceptions=True)
        self.fail('reconcile did not settle (loop?)')

    async def start(self):
        result = await self.m.async_reconcile_card(self.hass, self.receipt)
        self.m._watch(self.hass, self.receipt)
        await self.settle()
        return result

    def yaml(self, *urls):
        self.res(*((f'y{i}', url) for i, url in enumerate(urls)))
        self.hass.data['lovelace'] = {'mode': 'yaml', 'resources': self.resources}


class ReconcileTests(Harness):
    # Storage mode ------------------------------------------------------------
    async def test_storage_only_integration_creates_exactly_one_resource(self):
        self.assertEqual(await self.start(), 'integration')
        self.assertEqual(self.urls_now(), [self.own])
        self.assertFalse(self.urls, 'storage mode uses one resource, no extra module')
        self.assertEqual(self.persist['record'], {'id': 'new1', 'url': self.own})
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'integration')
        self.assertEqual(self.urls_now(), [self.own])

    async def test_storage_only_integration_updates_its_own_version(self):
        self.res(('own', self.m.OWN_PATH + '?v=6.2.1'), ('other', '/hacsfiles/other-card/other-card.js'))
        await self.start()
        self.assertEqual(self.items_now(), [('own', self.own), ('other', '/hacsfiles/other-card/other-card.js')])
        self.assertEqual(self.persist['record'], {'id': 'own', 'url': self.own})

    async def test_storage_plugin_only_same_version_is_switched_in_place(self):
        for path in (HACS + '?hacstag=1181460297', COMMUNITY + '?v=1181460297-v6.2.2'):
            self.plugin(self.ver(0))
            self.res(('hacs', path), ('other', '/hacsfiles/other-card/other-card.js'))
            self.persist.clear()
            await self.start()
            self.assertEqual(self.items_now()[0], ('hacs', self.own),
                             'same ID, integration URL: removing the Dashboard entry later does not touch it')
            self.assertEqual(self.urls_now()[1:], ['/hacsfiles/other-card/other-card.js'])
            self.assertEqual(self.persist['record'], {'id': 'hacs', 'url': self.own}, 'the switched resource is recorded')
            await self.m.async_unregister(self.hass, self.receipt)
            self.receipt = self.m.new_receipt(self.hass)

    async def test_storage_plugin_and_integration_tie_keeps_one_integration_resource(self):
        self.plugin(self.ver(0))
        self.res(('hacs', HACS + '?hacstag=1'), ('own', self.own))
        self.assertEqual(await self.start(), 'integration')
        self.assertEqual([item['id'] for item in self.resources.items], ['own'])

    async def test_storage_recorded_resource_is_kept_over_other_own_copies(self):
        self.persist['record'] = {'id': 'b', 'url': self.own}
        self.res(('a', self.m.OWN_PATH + '?v=6.1.3'), ('b', self.own), ('c', HACS))
        await self.start()
        self.assertEqual(self.items_now(), [('b', self.own)])

    async def test_storage_plugin_newer_keeps_the_hacs_resource_and_drops_its_own(self):
        self.plugin(self.ver(1))
        self.persist['record'] = {'id': 'own', 'url': self.own}
        self.res(('own', self.own), ('hacs', HACS + '?hacstag=2'))
        self.assertEqual(await self.start(), 'plugin')
        self.assertEqual(self.items_now(), [('hacs', HACS + '?hacstag=2')])
        self.assertFalse(self.urls)
        self.assertEqual(self.receipt['card_url'], HACS + '?hacstag=2')
        self.assertEqual(self.persist, {}, 'HACS manages the remaining resource')

    async def test_storage_plugin_newer_rewrites_a_switched_resource_back_in_place(self):
        # The 6.2.1 repair had moved the HACS resource to the integration URL.
        self.plugin(self.ver(1))
        self.res(('hacs', self.own))
        await self.start()
        self.assertEqual(self.items_now(), [('hacs', f'{HACS}?v={self.ver(1)}')])
        self.hass.config.components = {'lovelace'}  # Home Assistant's own catalog, no HACS
        self.res(('hacs', self.own))
        await self.m.async_reconcile_card(self.hass, self.receipt)
        self.assertEqual(self.urls_now(), [f'{COMMUNITY}?v={self.ver(1)}'])

    async def test_storage_plugin_newer_prefers_the_engine_path_and_removes_duplicates(self):
        self.plugin(self.ver(1))
        self.hass.config.components = {'lovelace'}
        self.res(('a', HACS + '?hacstag=1'), ('b', COMMUNITY + '?v=x'), ('own', self.own))
        await self.start()
        self.assertEqual([item['id'] for item in self.resources.items], ['b'])

    async def test_storage_integration_newer_switches_the_plugin_resource_in_place(self):
        self.plugin(self.ver(-1))
        self.res(('hacs', HACS + '?hacstag=1'))
        self.assertEqual(await self.start(), 'integration')
        self.assertEqual(self.items_now(), [('hacs', self.own)])

    async def test_storage_unknown_plugin_version_counts_as_a_tie(self):
        self.plugin(self.ver(0))
        Path(os.path.join(self.config_dir.name, *PLUGIN_DIR, 'ha-config-auditor.js')).write_text('// no header\n')
        self.res(('hacs', HACS))
        self.assertEqual(await self.start(), 'integration')
        self.assertEqual(self.urls_now(), [self.own])

    async def test_storage_other_paths_are_never_touched(self):
        manual = '/local/ha-config-auditor.js'
        renamed = '/local/community/ha-config-auditor-fork/ha-config-auditor.js'
        nested = '/hacsfiles/ha-config-auditor/sub/ha-config-auditor.js'
        self.res(('manual', manual), ('renamed', renamed), ('nested', nested))
        self.assertEqual(await self.start(), 'foreign_resource')
        self.assertEqual(self.urls_now(), [manual, renamed, nested], 'administrator copies stay, nothing is added')
        self.assertFalse(self.urls)
        self.res(('manual', manual), ('hacs', HACS))
        await self.m.async_reconcile_card(self.hass, self.receipt)
        self.assertEqual(self.urls_now(), [manual, self.own])
        self.urls.add('/local/extra/ha-config-auditor.js')  # frontend: extra_module_url by hand
        self.res()
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'foreign_resource')
        self.assertEqual(self.urls_now(), [])

    async def test_storage_managed_paths_are_exact(self):
        for url in ('/hacsfiles/ha-config-auditor/ha-config-auditor.js.gz', '/hacsfiles/ha-config-auditor/other.js',
                    'https://example.invalid/hacsfiles/ha-config-auditor/ha-config-auditor.js'):
            self.res(('x', url))
            await self.m.async_reconcile_card(self.hass, self.receipt)
            self.assertEqual(self.urls_now()[0], url, url)

    # Ownership record (6.2.0) ------------------------------------------------
    async def test_resource_of_6_1_3_without_a_record_is_adopted(self):
        self.res(('legacy', self.m.OWN_PATH + '?v=6.1.3'), ('legacy2', self.m.OWN_PATH + '?v=6.1.2'))
        self.assertEqual(await self.start(), 'integration')
        self.assertEqual(self.items_now(), [('legacy', self.own)])
        self.assertEqual(self.persist['record'], {'id': 'legacy', 'url': self.own})

    async def test_restart_reload_and_upgrade_keep_the_resource_id(self):
        await self.start()
        (old_id, _), = self.items_now()
        await self.m.async_unregister(self.hass, self.receipt)
        self.restart()
        self.m.VERSION = '9.9.9'  # the next version's start
        self.assertEqual(await self.start(), 'integration')
        self.assertEqual(self.items_now(), [(old_id, self.m.OWN_PATH + '?v=9.9.9')])
        self.assertEqual(self.persist['record'], {'id': old_id, 'url': self.m.OWN_PATH + '?v=9.9.9'})

    async def test_upgrade_is_journaled_and_a_failed_journal_changes_nothing(self):
        await self.start()
        old = self.urls_now()
        self.fail_save = True
        self.m.VERSION = '9.9.9'
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'existing_resource')
        self.assertEqual(self.urls_now(), old)
        self.fail_save = False
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'integration')
        self.assertEqual(self.urls_now(), [self.m.OWN_PATH + '?v=9.9.9'])

    async def test_interrupted_upgrade_is_recognised_after_a_restart(self):
        await self.start()
        new = self.m.OWN_PATH + '?v=9.9.9'
        self.persist['record'] = {'id': 'new1', 'url': self.own, 'pending_url': new}
        self.resources.items[0]['url'] = new
        self.restart()
        self.m.VERSION = '9.9.9'
        await self.start()
        self.assertEqual(self.items_now(), [('new1', new)])
        self.assertEqual(self.persist['record'], {'id': 'new1', 'url': new})

    async def test_a_resource_changed_while_journaled_is_not_overwritten(self):
        await self.start()
        self.m.VERSION = '9.9.9'
        store = self.m._resource_store(self.hass)
        save = store.async_save

        async def change_after_save(record):
            await save(record)
            if 'pending_url' in record:
                self.resources.items[0]['url'] = self.m.OWN_PATH + '?user=edit'

        store.async_save = change_after_save
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'existing_resource')
        self.assertEqual(self.urls_now(), [self.m.OWN_PATH + '?user=edit'])

    async def test_unreadable_record_leaves_resources_alone(self):
        self.res(('hacs', HACS))
        store = self.m._resource_store(self.hass)

        async def broken():
            raise OSError('synthetic')

        store.async_load = broken
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'existing_resource')
        self.assertEqual(self.items_now(), [('hacs', HACS)])

    async def test_failed_record_save_after_create_is_adopted_on_the_next_start(self):
        self.fail_save = True
        await self.start()
        self.assertEqual(self.persist, {})
        self.fail_save = False
        await self.m.async_unregister(self.hass, self.receipt)
        self.restart()
        await self.start()
        self.assertEqual(self.items_now(), [('new1', self.own)])
        self.assertEqual(self.persist['record'], {'id': 'new1', 'url': self.own})

    async def test_concurrent_passes_are_serialized(self):
        other = self.m.new_receipt(self.hass)
        await asyncio.gather(self.m.async_reconcile_card(self.hass, self.receipt),
                             self.m.async_reconcile_card(self.hass, other))
        self.assertEqual(self.urls_now(), [self.own])

    # Listener ----------------------------------------------------------------
    async def test_listener_dashboard_removed_brings_the_integration_resource_back(self):
        self.plugin(self.ver(1))
        self.res(('hacs', HACS + '?hacstag=2'))
        await self.start()
        self.assertEqual(self.urls_now(), [HACS + '?hacstag=2'])
        # HACS Remove: files first, then its resource; no restart.
        self.plugin(None)
        await self.resources.async_delete_item('hacs')
        await self.settle()
        self.assertEqual(self.urls_now(), [self.own])
        self.assertEqual(self.receipt['card_url'], self.own)

    async def test_listener_dashboard_removed_after_switch_changes_nothing(self):
        self.plugin(self.ver(0))
        self.res(('hacs', HACS))
        await self.start()
        before = self.resources.changes
        self.plugin(None)  # HACS finds no resource under its namespace to remove
        await self.settle()
        self.assertEqual(self.urls_now(), [self.own])
        self.assertEqual(self.resources.changes, before)

    async def test_listener_dashboard_update_newer_takes_over_older_hands_back(self):
        self.plugin(self.ver(0))
        self.res(('hacs', HACS + '?hacstag=1'))
        await self.start()
        self.assertEqual(self.urls_now(), [self.own])
        # HACS update to a newer version: new file, then a new resource (its own was switched).
        self.plugin(self.ver(2))
        await self.resources.async_create_item({'res_type': 'module', 'url': HACS + '?hacstag=3'})
        await self.settle()
        self.assertEqual(self.urls_now(), [HACS + '?hacstag=3'])
        # A later HACS update that is older than the integration again (e.g. rollback).
        self.plugin(self.ver(-1))
        await self.resources.async_update_item(self.resources.items[0]['id'], {'url': HACS + '?hacstag=0'})
        await self.settle()
        self.assertEqual(self.urls_now(), [self.own])

    async def test_listener_redownload_of_the_same_version_leaves_one_resource(self):
        self.plugin(self.ver(0))
        self.res(('own', self.own))
        await self.start()
        self.plugin(self.ver(0))
        await self.resources.async_create_item({'res_type': 'module', 'url': COMMUNITY + '?v=1-v6'})
        await self.settle()
        self.assertEqual(self.items_now(), [('own', self.own)])

    async def test_listener_settles_without_a_loop_and_stops_after_unload(self):
        self.plugin(self.ver(0))
        self.res(('a', HACS), ('b', COMMUNITY), ('own', self.own))
        await self.start()
        changes = self.resources.changes
        await self.m.async_reconcile_card(self.hass, self.receipt)
        await self.settle()
        self.assertEqual(self.resources.changes, changes, 'an idempotent pass changes nothing')
        self.assertLessEqual(changes, 3)
        await self.m.async_unregister(self.hass, self.receipt)
        self.assertEqual(self.resources.listeners, [])
        await self.resources.async_create_item({'res_type': 'module', 'url': HACS})
        await self.settle()
        self.assertEqual(len(self.resources.items), 2, 'no reconcile after unload')
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'unavailable')

    async def test_unload_fences_inflight_resource_load(self):
        started, resume = asyncio.Event(), asyncio.Event()

        async def load():
            started.set()
            await resume.wait()

        self.resources.loaded = False
        self.resources.async_load = load
        pending = asyncio.create_task(self.m.async_reconcile_card(self.hass, self.receipt))
        await started.wait()
        cleanup = asyncio.create_task(self.m.async_unregister(self.hass, self.receipt))
        await asyncio.sleep(0)
        resume.set()
        self.assertEqual(await pending, 'unavailable')
        await cleanup
        self.assertEqual(self.resources.items, [])

    # YAML mode ---------------------------------------------------------------
    async def test_yaml_is_never_edited_and_the_module_is_added_only_without_a_working_copy(self):
        cases = [
            ((), None, True),                         # only integration, nothing listed
            ((self.own,), None, False),               # integration listed by hand
            ((HACS,), '0', False),                    # plugin listed, file there (tie)
            ((HACS,), '1', False),                    # plugin newer
            ((COMMUNITY + '?v=1',), '-1', False),     # integration newer: YAML still not edited
            ((HACS,), None, True),                    # plugin listed but its files are gone
            ((HACS, self.own), '0', False),           # both listed
            (('https://cdn.example/ha-config-auditor.js',), None, False),  # unknown path counts as working
        ]
        for listed, plugin, extra in cases:
            self.plugin(None if plugin is None else self.ver(int(plugin)))
            self.yaml(*listed)
            receipt = self.m.new_receipt(self.hass)
            result = await self.m.async_reconcile_card(self.hass, receipt)
            self.assertEqual(bool(receipt['extra_url']), extra, (listed, plugin))
            self.assertEqual(result, 'extra_module' if extra else 'existing_resource')
            self.assertEqual(self.urls_now(), list(listed), 'YAML resources are never changed')
            self.assertEqual(self.resources.changes, 0)
            await self.m.async_unregister(self.hass, receipt)
            self.assertFalse(self.urls)

    async def test_yaml_recheck_follows_the_dashboard_download(self):
        self.plugin(self.ver(0))
        self.yaml(HACS)
        await self.start()
        self.assertFalse(self.urls)
        self.assertEqual(len(self.intervals), 1)
        self.plugin(None)  # HACS Remove in YAML mode: files go, YAML still lists the path
        self.intervals[0](None)
        await self.settle()
        self.assertEqual(self.urls, {self.own})
        self.assertEqual(self.receipt['card_url'], self.own)
        self.plugin(self.ver(0))  # downloaded again
        self.intervals[0](None)
        await self.settle()
        self.assertFalse(self.urls)
        self.assertEqual(self.urls_now(), [HACS])
        await self.m.async_unregister(self.hass, self.receipt)
        self.assertEqual(self.intervals, [])

    async def test_yaml_keeps_a_foreign_extra_module_and_removes_only_its_own(self):
        self.yaml()
        await self.start()
        self.urls.add('/local/foreign-module.js')
        await self.m.async_unregister(self.hass, self.receipt)
        self.assertEqual(self.urls, {'/local/foreign-module.js'})

    async def test_without_resources_the_module_is_added(self):
        self.hass.data['lovelace'] = None
        self.assertEqual(await self.m.async_reconcile_card(self.hass, self.receipt), 'extra_module')
        self.assertEqual(self.urls, {self.own})

    # Removal -----------------------------------------------------------------
    async def test_remove_entry_hands_the_resource_back_to_the_dashboard_download(self):
        self.plugin(self.ver(-1))
        self.persist['record'] = {'id': 'hacs', 'url': self.own}
        self.res(('hacs', self.own), ('other', '/hacsfiles/other-card/other-card.js'))
        self.assertEqual(await self.m.async_remove_card_resources(self.hass), 'plugin')
        self.assertEqual(self.items_now(), [('hacs', f'{HACS}?v={self.ver(-1)}'),
                                            ('other', '/hacsfiles/other-card/other-card.js')])
        self.assertEqual(self.persist, {}, 'a later installation starts clean')

    async def test_remove_entry_without_the_download_removes_only_its_resources(self):
        self.persist['record'] = {'id': 'own', 'url': self.own}
        self.res(('own', self.own), ('other', '/hacsfiles/other-card/other-card.js'),
                 ('manual', '/local/ha-config-auditor.js'), ('by-hand', self.m.OWN_PATH + '?v=mine'))
        self.assertEqual(await self.m.async_remove_card_resources(self.hass), 'removed')
        self.assertEqual(self.urls_now(), ['/hacsfiles/other-card/other-card.js', '/local/ha-config-auditor.js'])
        self.assertEqual(self.persist, {})

    async def test_remove_entry_with_a_plugin_resource_already_there_drops_the_own_one(self):
        self.plugin(self.ver(0))
        self.res(('own', self.own), ('hacs', HACS + '?hacstag=1'))
        self.assertEqual(await self.m.async_remove_card_resources(self.hass), 'removed')
        self.assertEqual(self.urls_now(), [HACS + '?hacstag=1'])

    async def test_remove_entry_never_edits_yaml(self):
        self.plugin(self.ver(0))
        self.yaml(self.own)
        self.assertIsNone(await self.m.async_remove_card_resources(self.hass))
        self.assertEqual(self.urls_now(), [self.own])

    # Panel -------------------------------------------------------------------
    async def test_panel_imports_the_module_the_dashboards_load(self):
        self.plugin(self.ver(1))
        self.res(('hacs', HACS + '?hacstag=9'))
        self.receipt = await self.m.async_register(self.hass, True)
        await self.settle()
        panel = self.hass.data['panels'][self.m.PANEL_URL_PATH]
        self.assertEqual(panel.config['_panel_custom']['module_url'], HACS + '?hacstag=9')
        self.assertEqual(panel.config['_panel_custom']['name'], 'ha-config-auditor-panel')
        self.plugin(None)
        await self.resources.async_delete_item('hacs')
        await self.settle()
        self.assertEqual(panel.config['_panel_custom']['module_url'], self.own)
        await self.m.async_unregister(self.hass, self.receipt)
        self.assertNotIn(self.m.PANEL_URL_PATH, self.hass.data['panels'])

    async def test_panel_of_another_owner_is_left_alone(self):
        other = types.SimpleNamespace(config={})
        self.hass.data['panels'][self.m.PANEL_URL_PATH] = other
        self.receipt = await self.m.async_register(self.hass, True)
        self.assertIsNone(self.receipt['panel'])
        await self.m.async_unregister(self.hass, self.receipt)
        self.assertIs(self.hass.data['panels'][self.m.PANEL_URL_PATH], other)

    async def test_yaml_panel_imports_the_module_the_integration_adds(self):
        self.yaml()
        self.receipt = await self.m.async_register(self.hass, True)
        panel = self.hass.data['panels'][self.m.PANEL_URL_PATH]
        self.assertEqual(panel.config['_panel_custom']['module_url'], self.own)
        self.assertEqual(self.urls, {self.own})
        await self.m.async_unregister(self.hass, self.receipt)
        self.assertFalse(self.urls)


if __name__ == '__main__':
    unittest.main()
