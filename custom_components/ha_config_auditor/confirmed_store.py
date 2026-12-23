"""Saves that count only when Home Assistant's Store really wrote them."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

from homeassistant.helpers.storage import Store

# Home Assistant 2026 serialises in the event loop unless told not to; 2025.2
# has no such option and always serialises in the executor.
_OFF_LOOP = ({"serialize_in_event_loop": False}
             if "serialize_in_event_loop" in inspect.signature(Store.__init__).parameters else {})


def _read_file(path: str, version: int) -> Any:
    """The stored data straight from the disk; None only when there is no file (or an empty object)."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return None
    data = json.loads(raw)
    if data == {}:
        return None
    if not isinstance(data, dict) or data.get("version") != version or data.get("data") is None:
        raise ValueError("not a stored file of this version")
    return data["data"]


class DiskStore(Store):
    """A Store that says "no file" only when there is none.

    Home Assistant lists the storage folder once, at its start, and answers
    ``None`` from that list. A file put back from a backup later would look
    missing, and the next save would replace it. A file that cannot be read
    raises here, so it is never replaced. Large files are serialised off the loop.
    """

    def __init__(self, hass: Any, version: int, key: str, **kwargs: Any) -> None:
        super().__init__(hass, version, key, **_OFF_LOOP, **kwargs)
        self._disk_version = version

    async def async_load(self) -> Any:
        data = await super().async_load()
        if data is None:
            data = await self.hass.async_add_executor_job(_read_file, self.path, self._disk_version)
        return data


class StoreWriteError(Exception):
    """The file could not be written; the previous one is unchanged."""


async def async_save_confirmed(store, data: Any) -> None:
    """Save and read back.

    ``Store.async_save`` writes atomically, but it only logs a write error (for
    example a full disk) instead of raising it, so the caller would report
    something as saved that is not.
    """
    await store.async_save(data)
    if await store.async_load() != data:
        raise StoreWriteError(store.key)
