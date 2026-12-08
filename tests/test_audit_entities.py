"""Synthetic entity lifecycle and authorization tests, no HA runtime required."""
import importlib
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / 'custom_components/ha_config_auditor'
PKG = 'entity_fixture'
pkg = ModuleType(PKG); pkg.__path__ = [str(ROOT)]
class Entity:
    _context = None
    async def async_added_to_hass(self): pass
    def async_on_remove(self, callback): self.remove = callback
    def async_write_ha_state(self): self.updates += 1
class SensorEntity(Entity): pass
class BinarySensorEntity(Entity): pass
class ButtonEntity(Entity): pass
class HomeAssistantError(Exception): pass
modules = {PKG: pkg}
for name in ['homeassistant', 'homeassistant.helpers', 'homeassistant.helpers.entity',
             'homeassistant.components', 'homeassistant.components.sensor',
             'homeassistant.components.binary_sensor', 'homeassistant.components.button',
             'homeassistant.exceptions', 'homeassistant.helpers.device_registry', PKG + '.audit', PKG + '.const']:
    modules[name] = ModuleType(name)
modules['homeassistant.helpers.entity'].Entity = Entity
modules['homeassistant.components.sensor'].SensorEntity = SensorEntity
modules['homeassistant.components.sensor'].SensorDeviceClass = SimpleNamespace(TIMESTAMP='timestamp')
modules['homeassistant.components.sensor'].SensorStateClass = SimpleNamespace(MEASUREMENT='measurement')
modules['homeassistant.helpers.device_registry'].DeviceInfo = dict
modules['homeassistant.helpers.device_registry'].DeviceEntryType = SimpleNamespace(SERVICE='service')
modules[PKG+'.const'].DOMAIN = 'ha_config_auditor'
modules[PKG+'.const'].VERSION = 'test'
modules['homeassistant.components.binary_sensor'].BinarySensorEntity = BinarySensorEntity
modules['homeassistant.components.binary_sensor'].BinarySensorDeviceClass = SimpleNamespace(PROBLEM='problem')
modules['homeassistant.components.button'].ButtonEntity = ButtonEntity
modules['homeassistant.exceptions'].HomeAssistantError = HomeAssistantError
modules[PKG+'.audit'].async_run_audit = None
with patch.dict(sys.modules, modules):
    state_module = importlib.import_module(PKG+'.audit_state')
    sensors = importlib.import_module(PKG+'.sensor')
    binary = importlib.import_module(PKG+'.binary_sensor')
    button = importlib.import_module(PKG+'.button')


def report(*statuses):
    return {'generated_at':'2026-12-03T10:00:00+00:00', 'findings':[
        {'status': status, 'detail':'CANARY', 'evidence':'SECRET'} for status in statuses]}

class EntityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = state_module.AuditState()
        self.entry = SimpleNamespace(entry_id='entry', runtime_data=SimpleNamespace(audit_state=self.state))

    async def test_updates_unknown_zero_incomplete_and_cleanup(self):
        sensor = sensors.AuditSensor(self.entry, 'fail', 'Errors'); sensor.updates = 0
        problem = binary.AuditProblem(self.entry); problem.updates = 0
        await sensor.async_added_to_hass(); await problem.async_added_to_hass()
        self.assertFalse(sensor.available); self.assertIsNone(sensor.native_value)
        self.assertTrue(self.state.publish(report('pass')))
        self.assertTrue(sensor.available); self.assertEqual(sensor.native_value, 0)
        self.assertFalse(problem.is_on); self.assertEqual(sensor.updates, 1)
        self.state.publish(report('skipped')); self.assertIsNone(problem.is_on)
        self.state.publish(report('warning', 'skipped')); self.assertTrue(problem.is_on)
        self.assertNotIn('CANARY', repr(self.state.snapshot)); self.assertNotIn('SECRET', repr(self.state.snapshot))
        old = self.state.snapshot
        self.assertFalse(self.state.publish(report('new_status'))); self.assertEqual(old, self.state.snapshot)
        sensor.remove(); self.state.publish(report('fail'))
        self.assertEqual(sensor.updates, 3); self.assertEqual(problem.updates, 4)
        self.state.active = False; self.assertFalse(sensor.available)
        self.assertFalse(self.state.publish(report('pass')))

    async def test_cached_report_is_scoped_to_confirmed_instance(self):
        first = report('warning')
        self.state.cache_report(first, 'instance-a')
        self.assertEqual(self.state.cached_report('instance-a'), first)
        self.assertIsNone(self.state.cached_report('instance-b'))
        self.assertIsNone(self.state.cached_report(None))
        self.assertIsNone(self.state.cached_report('instance-a'))

    async def test_button_enforces_context_and_revocation(self):
        entity = button.AuditButton(self.entry)
        user = SimpleNamespace(is_admin=True, is_active=True)
        async def get_user(uid): return user if uid == 'admin' else None
        entity.hass = SimpleNamespace(auth=SimpleNamespace(async_get_user=get_user))
        calls = []
        async def audit(hass): calls.append(1); return report('fail')
        with patch.object(button, 'async_run_audit', audit):
            entity._context = SimpleNamespace(user_id='someone-else')
            with self.assertRaises(HomeAssistantError): await entity.async_press()
            entity._context = SimpleNamespace(user_id='admin')
            user.is_admin = False
            with self.assertRaises(HomeAssistantError): await entity.async_press()
            self.assertEqual(calls, [])
            user.is_admin = True; await entity.async_press()
            self.assertEqual(self.state.snapshot['fail'], 1)
            async def revoke(hass): user.is_admin = False; return report('pass')
            with patch.object(button, 'async_run_audit', revoke):
                with self.assertRaises(HomeAssistantError): await entity.async_press()
            self.assertEqual(self.state.snapshot['fail'], 1)
            user.is_admin = True
            async def unload(hass): self.state.active = False; return report('pass')
            with patch.object(button, 'async_run_audit', unload):
                with self.assertRaises(HomeAssistantError): await entity.async_press()
            self.assertEqual(self.state.snapshot['fail'], 1)

    async def test_button_updates_repairs_and_cache_only_after_authorization(self):
        entity = button.AuditButton(self.entry)
        self.entry.options = {'create_repairs': True}
        user = SimpleNamespace(is_admin=True, is_active=True)
        async def get_user(uid): return user
        entity.hass = SimpleNamespace(auth=SimpleNamespace(async_get_user=get_user))
        entity._context = SimpleNamespace(user_id='admin')
        async def audit(hass): return report('warning')
        async def source(hass, uid): return {'instance':'instance-a'}
        calls = []
        repairs = ModuleType(PKG+'.repairs')
        repairs.async_sync_issues = lambda hass, result: calls.append(result)
        with patch.dict(sys.modules, {PKG+'.repairs':repairs}), patch.object(button, 'async_run_audit', audit), patch.object(button, 'async_report_source', source):
            await entity.async_press()
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.state.cached_report('instance-a'), calls[0])

    async def test_button_runs_for_automation_without_user(self):
        entity = button.AuditButton(self.entry)
        async def get_user(uid): raise AssertionError('no user lookup for system context')
        entity.hass = SimpleNamespace(auth=SimpleNamespace(async_get_user=get_user))
        async def audit(hass): return report('warning')
        with patch.object(button, 'async_run_audit', audit):
            entity._context = SimpleNamespace(user_id=None)
            await entity.async_press()
            self.assertEqual(self.state.snapshot['warning'], 1)
            entity._context = None
            await entity.async_press()
            self.state.active = False
            with self.assertRaises(HomeAssistantError): await entity.async_press()
