"""Keep the administrator's settings and history when the integration is removed (6.2.6).

Before 6.2.6 removing Config Auditor deleted the stored audit reports, and the
options (sidebar panel, Repairs, notifications) went with the config entry,
so adding it again started from the defaults. Now, on removal, the options,
the stored reports and the notification memory are copied into one recovery
Store; a new entry takes them back and the recovery copy is deleted.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.helpers.storage import Store

from .confirmed_store import DiskStore, async_save_confirmed
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORE_KEY = f"{DOMAIN}.recovery"
STORE_VERSION = 1
# Options a new entry may take back; anything else in an old file is ignored.
OPTION_KEYS = ("show_panel", "create_repairs", "notify_errors", "notify_warnings", "notify_services")


def recovery_store(hass) -> Store:
    return DiskStore(hass, STORE_VERSION, STORE_KEY, private=True, atomic_writes=True)


def clean_options(options: Any) -> dict[str, Any]:
    if not isinstance(options, dict):
        return {}
    result: dict[str, Any] = {}
    for key in OPTION_KEYS:
        value = options.get(key)
        if key == "notify_services":
            if isinstance(value, list) and all(isinstance(item, str) for item in value):
                result[key] = list(value)
        elif isinstance(value, bool):
            result[key] = value
    return result


async def _load(store: Store) -> Any:
    try:
        return await store.async_load()
    except Exception:  # noqa: BLE001 - a damaged file stays where it is
        _LOGGER.warning("Config Auditor could not read %s; it is left unchanged", store.key, exc_info=True)
        raise


async def async_keep(hass, options: Any, stores: dict[str, Store], recovery: Store | None = None) -> bool:
    """On removal: copy options and the given Stores into the recovery Store.

    A Store is deleted only after its copy is saved; an unreadable file stays.
    An earlier copy is still there when a new entry could not take it back: what
    this entry does not have, or cannot read, is kept from that copy.
    """
    recovery = recovery or recovery_store(hass)
    # Raises when the earlier copy cannot be read: then it is not replaced.
    earlier = await recovery.async_load()
    earlier = earlier if isinstance(earlier, dict) else {}
    kept_stores = earlier.get("stores") if isinstance(earlier.get("stores"), dict) else {}
    payload: dict[str, Any] = {
        "options": {**clean_options(earlier.get("options")), **clean_options(dict(options or {}))},
        "stores": {name: data for name, data in kept_stores.items() if name in stores},
    }
    kept: list[Store] = []
    for name, store in stores.items():
        try:
            data = await _load(store)
        except Exception:  # noqa: BLE001
            continue
        if data is not None:
            payload["stores"][name] = data
            kept.append(store)
    # Raises when the copy was not written: then the originals stay.
    await async_save_confirmed(recovery, payload)
    for store in kept:
        await store.async_remove()
    return True


async def async_restore(hass, stores: dict[str, Store], recovery: Store | None = None) -> dict[str, Any] | None:
    """On setup: Stores that are empty take the recovered data.

    Returns the recovered options (for an entry without options), or None
    when there was nothing to restore.
    """
    recovery = recovery or recovery_store(hass)
    try:
        raw = await recovery.async_load()
    except Exception:  # noqa: BLE001 - setup continues with the defaults
        _LOGGER.warning("Config Auditor could not read its recovered settings", exc_info=True)
        return None
    if not isinstance(raw, dict):
        return None
    saved = raw.get("stores") if isinstance(raw.get("stores"), dict) else {}
    for name, store in stores.items():
        data = saved.get(name)
        if data is None:
            continue
        try:
            if await store.async_load() is None:
                await async_save_confirmed(store, data)
        except Exception:  # noqa: BLE001 - keep the recovery copy for the next try
            _LOGGER.warning("Config Auditor could not restore %s", store.key, exc_info=True)
            return None
    await recovery.async_remove()
    return clean_options(raw.get("options"))
