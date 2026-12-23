"""Manual audit reports kept by the integration, per Home Assistant user.

The card saves reports by hand in the browser (localStorage). With the
integration installed it imports them once, and later saves, into this Store,
so they are not tied to one browser. Only the reviewed report schema of the
card is accepted (explicit check identities and states, opaque references):
never raw findings, names, addresses or user data. Size is bounded per user.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .confirmed_store import StoreWriteError, async_save_confirmed

STORE_KEY = "ha_config_auditor.manual_reports"
STORE_VERSION = 1
DATA_STORE = "ha_config_auditor_manual_reports"

# Same limits as the card: at most 20 reports per card scope (storage_key).
MAX_REPORTS = 20
MAX_SCOPES_PER_USER = 16
MAX_CHECKS = 64
MAX_REPORT_BYTES = 16 * 1024

CODES = ("success", "partial", "unconfirmed", "error", "not_checked", "no_data")
SEVERITIES = ("critical", "warning", "info", "pass", "unknown")
CATEGORIES = ("updates", "addons", "network", "inventory", "configuration", "authentication", "server")
LIMITS = (
    "finding_only_missing_not_resolved",
    "no_remote_probe",
    "bounded_server_scan",
    "unreviewed_or_availability_findings_omitted",
)


def _exact_int(value: int):
    def validate(item: Any) -> int:
        if type(item) is not int or item != value:
            raise vol.Invalid(f"expected {value}")
        return item
    return validate


def _count(item: Any) -> int:
    if type(item) is not int or not 0 <= item <= 10_000:
        raise vol.Invalid("expected a count")
    return item


def _bounded_size(report: dict) -> dict:
    if len(json.dumps(report, separators=(",", ":"))) > MAX_REPORT_BYTES:
        raise vol.Invalid("report too large")
    return report


_OPAQUE = vol.All(str, vol.Match(r"^c-[a-f0-9]{32}$"))
STORAGE_KEY = vol.All(str, vol.Length(min=1, max=64))

CHECK_SCHEMA = vol.Schema({
    vol.Required("id"): vol.All(str, vol.Match(r"^[a-z][a-z0-9_]{0,63}$")),
    vol.Required("category"): vol.In(CATEGORIES),
    vol.Required("status"): vol.In(CODES),
    vol.Required("severity"): vol.In(SEVERITIES),
})

CONTEXT_SCHEMA = vol.Any(None, vol.Schema({
    vol.Required("owner"): _OPAQUE,
    vol.Required("instance"): _OPAQUE,
    vol.Required("scope"): _OPAQUE,
    vol.Required("source"): vol.In(("core_uuid_readonly", "browser_session")),
}))

REPORT_SCHEMA = vol.All(vol.Schema({
    vol.Required("schema"): _exact_int(1),
    vol.Required("method"): vol.All(str, vol.In(("config-findings-v1",))),
    vol.Required("id"): vol.All(str, vol.Match(r"^r-[a-f0-9]{32}$")),
    vol.Required("timestamp"): vol.All(str, vol.Match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")),
    vol.Required("scope"): vol.All(str, vol.In(("current-card-audit",))),
    vol.Required("source"): vol.All(str, vol.In(("browser-and-config-auditor",))),
    vol.Required("serverVersion"): vol.Any(None, vol.All(str, vol.Match(
        r"^\d{1,4}\.\d{1,4}\.\d{1,4}(?:-(?:alpha|beta|rc)(?:\.\d{1,4})?)?$"))),
    vol.Required("status"): vol.In(("success", "partial")),
    vol.Required("counts"): vol.Schema({vol.Required(code): _count for code in CODES}),
    vol.Required("checks"): vol.All([CHECK_SCHEMA], vol.Length(min=1, max=MAX_CHECKS)),
    vol.Required("limits"): vol.All([vol.In(LIMITS)], vol.Length(max=len(LIMITS))),
    vol.Required("context"): CONTEXT_SCHEMA,
}), _bounded_size)

REPORTS_SCHEMA = vol.All([REPORT_SCHEMA], vol.Length(max=MAX_REPORTS))


class ReportLimitError(Exception):
    """The user already keeps reports for the maximum number of card scopes."""


class ReportStoreError(Exception):
    """The stored reports could not be read or written; the file is unchanged."""


class ReportStoreDamagedError(ReportStoreError):
    """Home Assistant set the damaged file aside and the user has not reacted yet."""


def _damage_open(hass: HomeAssistant) -> bool:
    """Whether Home Assistant's own Repairs issue about the damaged reports file is open.

    For a file that is not valid JSON, ``Store.async_load`` renames it to
    ``.corrupt.<time>``, creates a persistent issue and answers as if there had
    never been a file. Until the user confirms (or ignores) that issue, an empty
    list would hide the loss, and a new file would be in the way of a restored one.
    """
    from homeassistant.helpers import issue_registry as ir  # noqa: PLC0415

    prefix = f"storage_corruption_{STORE_KEY}_"
    return any(domain == "homeassistant" and issue_id.startswith(prefix)
               and issue.active and issue.dismissed_version is None
               for (domain, issue_id), issue in ir.async_get(hass).issues.items())


def _read_file(path: str) -> Any:
    """The stored data straight from the disk; None only when there is no file (or an empty object)."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return None
    data = json.loads(raw)
    if data == {}:
        return None
    if not isinstance(data, dict) or data.get("version") != STORE_VERSION or data.get("data") is None:
        raise ValueError("not a reports file of this version")
    return data["data"]


class ReportStore(Store):
    """A Store that says "no file" only when there is none.

    Home Assistant lists the storage folder once, at its start, and answers
    ``None`` from that list. A file put back from a backup later would look
    missing, and the next save would replace it. A file that cannot be read
    raises here, so it is never replaced.
    """

    async def async_load(self) -> Any:
        data = await super().async_load()
        if data is None:
            data = await self.hass.async_add_executor_job(_read_file, self.path)
        return data


class ManualReportStore:
    """Per-user report lists, read and written under one lock."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store = ReportStore(hass, STORE_VERSION, STORE_KEY, private=True, atomic_writes=True)
        self._lock = asyncio.Lock()

    async def _load(self) -> dict:
        """The stored reports; a file that cannot be understood is never replaced with an empty one."""
        try:
            data = await self._store.async_load()
        except Exception as err:  # noqa: BLE001 - unreadable, or written by a newer version
            raise ReportStoreError("read") from err
        if data is None:
            if _damage_open(self._hass):
                raise ReportStoreDamagedError("damaged file set aside")
            return {"users": {}}
        users = data.get("users") if isinstance(data, dict) else None
        if not isinstance(users, dict) or not all(
                isinstance(scopes, dict) and all(isinstance(reports, list) for reports in scopes.values())
                for scopes in users.values()):
            raise ReportStoreError("read")
        return {"users": users}

    async def _save(self, data: dict) -> None:
        try:
            await async_save_confirmed(self._store, data)
        except StoreWriteError as err:
            raise ReportStoreError("write") from err

    async def async_list(self, user_id: str, storage_key: str) -> list[dict]:
        async with self._lock:
            data = await self._load()
        return deepcopy(data["users"].get(user_id, {}).get(storage_key, []))

    async def async_import(self, user_id: str, storage_key: str, reports: list[dict]) -> dict[str, int]:
        """Add reports not stored yet (by report ID); a repeat import adds nothing."""
        async with self._lock:
            data = await self._load()
            scopes = data["users"].setdefault(user_id, {})
            if storage_key not in scopes and len(scopes) >= MAX_SCOPES_PER_USER:
                raise ReportLimitError
            current = scopes.get(storage_key, [])
            known = {report["id"] for report in current}
            added = []
            for report in reports:
                if report["id"] not in known:
                    known.add(report["id"])
                    added.append(deepcopy(report))
            merged = sorted([*current, *added], key=lambda report: report["timestamp"], reverse=True)[:MAX_REPORTS]
            imported = len({report["id"] for report in added} & {report["id"] for report in merged})
            if merged != current:
                scopes[storage_key] = merged
                await self._save(data)
            return {"imported": imported, "total": len(merged)}

    async def async_clear(self, user_id: str, storage_key: str) -> int:
        async with self._lock:
            data = await self._load()
            scopes = data["users"].get(user_id, {})
            removed = len(scopes.pop(storage_key, []))
            if not scopes:
                data["users"].pop(user_id, None)
            if removed:
                await self._save(data)
            return removed

    @property
    def store(self) -> Store:
        """The underlying Store, kept as a recovery copy when the integration is removed."""
        return self._store

    async def async_remove(self) -> None:
        async with self._lock:
            await self._store.async_remove()


def get_store(hass: HomeAssistant) -> ManualReportStore:
    if DATA_STORE not in hass.data:
        hass.data[DATA_STORE] = ManualReportStore(hass)
    return hass.data[DATA_STORE]


async def async_remove_store(hass: HomeAssistant) -> None:
    """Delete the stored reports."""
    await get_store(hass).async_remove()
    hass.data.pop(DATA_STORE, None)


def forget_store(hass: HomeAssistant) -> None:
    """Drop the in-memory handle after removal; a new entry opens the file again."""
    hass.data.pop(DATA_STORE, None)
