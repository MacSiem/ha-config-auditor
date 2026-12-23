"""6.2.1: imported manual reports are stored per user and card scope, without duplicates."""
import asyncio
import copy
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "ha_config_auditor"


def report(index, day="06"):
    return {"id": f"r-{index:032x}", "timestamp": f"2026-12-{day}T08:{index:02d}:00.000Z", "schema": 1}


class StoreTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.disk = {}
        disk = self.disk
        vol = types.ModuleType("voluptuous")
        identity = lambda *a, **k: (lambda value: value)
        for name in ("All", "Any", "In", "Match", "Length", "Schema"):
            setattr(vol, name, identity)
        vol.Required = lambda key: key
        vol.Invalid = ValueError
        storage = types.ModuleType("homeassistant.helpers.storage")

        class Store:
            def __init__(self, hass, version, key, private=False, atomic_writes=False):
                self.hass, self.key, self.private = hass, key, private
                self.path = str(ROOT / "no-such-file")

            async def async_load(self):
                return copy.deepcopy(disk.get(self.key))

            async def async_save(self, data):
                disk[self.key] = copy.deepcopy(data)

            async def async_remove(self):
                disk.pop(self.key, None)

        storage.Store = Store
        # No open Repairs issue about a damaged file; the real one is in tests_ha.
        helpers = types.ModuleType("homeassistant.helpers")
        helpers.__path__ = []
        helpers.issue_registry = types.SimpleNamespace(async_get=lambda hass: types.SimpleNamespace(issues={}))
        core = types.ModuleType("homeassistant.core")
        core.HomeAssistant = object
        package = types.ModuleType("ca_reports_fixture")
        package.__path__ = [str(ROOT)]
        modules = {"voluptuous": vol, storage.__name__: storage, helpers.__name__: helpers, core.__name__: core, package.__name__: package}
        p = patch.dict(sys.modules, modules)
        p.start()
        self.addCleanup(p.stop)
        spec = importlib.util.spec_from_file_location("ca_reports_fixture.manual_reports", ROOT / "manual_reports.py")
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        async def executor(job, *args):
            return job(*args)

        self.hass = types.SimpleNamespace(data={}, async_add_executor_job=executor)
        self.store = self.mod.get_store(self.hass)

    async def test_import_is_idempotent_and_newest_first(self):
        first = await self.store.async_import("admin", "default", [report(1), report(2)])
        self.assertEqual(first, {"imported": 2, "total": 2})
        again = await self.store.async_import("admin", "default", [report(2), report(1)])
        self.assertEqual(again, {"imported": 0, "total": 2}, "a repeat import adds nothing")
        listed = await self.store.async_list("admin", "default")
        self.assertEqual([r["id"] for r in listed], [report(2)["id"], report(1)["id"]])

    async def test_reports_are_per_user_and_scope(self):
        await self.store.async_import("admin", "default", [report(1)])
        await self.store.async_import("admin", "kitchen", [report(2)])
        await self.store.async_import("other", "default", [report(3)])
        self.assertEqual([r["id"] for r in await self.store.async_list("admin", "default")], [report(1)["id"]])
        self.assertEqual([r["id"] for r in await self.store.async_list("admin", "kitchen")], [report(2)["id"]])
        self.assertEqual([r["id"] for r in await self.store.async_list("other", "default")], [report(3)["id"]])
        self.assertEqual(await self.store.async_list("nobody", "default"), [])
        self.assertEqual(await self.store.async_clear("admin", "kitchen"), 1)
        self.assertEqual(await self.store.async_list("admin", "kitchen"), [])
        self.assertEqual([r["id"] for r in await self.store.async_list("admin", "default")], [report(1)["id"]])

    async def test_limits(self):
        await self.store.async_import("admin", "default", [report(i) for i in range(1, 21)])
        result = await self.store.async_import("admin", "default", [report(30, day="07")])
        self.assertEqual(result, {"imported": 1, "total": 20}, "at most 20 reports per scope, newest kept")
        old = await self.store.async_import("admin", "default", [report(40, day="01")])
        self.assertEqual(old, {"imported": 0, "total": 20}, "an older report beyond the limit is not kept")
        for index in range(15):
            await self.store.async_import("admin", f"scope{index}", [report(index + 1)])
        with self.assertRaises(self.mod.ReportLimitError):
            await self.store.async_import("admin", "one-too-many", [report(1)])

    async def test_a_report_that_was_not_written_is_not_reported_as_saved(self):
        await self.store.async_import("admin", "default", [report(1)])
        before = copy.deepcopy(self.disk)

        async def swallowed(_data):
            """Home Assistant logs a write error (full disk) and returns normally."""

        self.store.store.async_save = swallowed
        with self.assertRaises(self.mod.ReportStoreError):
            await self.store.async_import("admin", "default", [report(2)])
        with self.assertRaises(self.mod.ReportStoreError):
            await self.store.async_clear("admin", "default")
        self.assertEqual(self.disk, before)

    async def test_a_file_of_another_shape_is_never_replaced(self):
        for data in ([], {}, {"users": []}, {"users": {"admin": []}}, {"users": {"admin": {"default": {}}}}):
            with self.subTest(data=data):
                self.disk[self.mod.STORE_KEY] = copy.deepcopy(data)
                for call in (self.store.async_import("admin", "default", [report(1)]),
                             self.store.async_list("admin", "default"), self.store.async_clear("admin", "default")):
                    with self.assertRaises(self.mod.ReportStoreError):
                        await call
                self.assertEqual(self.disk[self.mod.STORE_KEY], data)

    async def test_concurrent_imports_do_not_lose_reports(self):
        await asyncio.gather(*(self.store.async_import("admin", "default", [report(i)]) for i in range(1, 6)))
        self.assertEqual(len(await self.store.async_list("admin", "default")), 5)

    async def test_store_is_private_and_removed_with_the_integration(self):
        await self.store.async_import("admin", "default", [report(1)])
        self.assertTrue(self.store._store.private)
        await self.mod.async_remove_store(self.hass)
        self.assertEqual(self.disk, {})


if __name__ == "__main__":
    unittest.main()
