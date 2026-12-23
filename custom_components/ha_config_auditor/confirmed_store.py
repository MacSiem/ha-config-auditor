"""Saves that count only when Home Assistant's Store really wrote them."""

from __future__ import annotations

from typing import Any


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
