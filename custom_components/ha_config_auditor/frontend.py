"""Serve the bundled card and register it with Lovelace and the sidebar."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    CARD_ELEMENT,
    CARD_FILENAME,
    CARD_URL,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
    STATIC_URL_BASE,
    VERSION,
)

_LOGGER = logging.getLogger(__name__)

DATA_STATIC = "ha_config_auditor_static_registered"
DATA_EXTRA_URL = "ha_config_auditor_extra_url"
DATA_OWNED_RESOURCE = "ha_config_auditor_owned_resource"
DATA_RESOURCE_LOCK = "ha_config_auditor_resource_lock"
RESOURCE_STORE_KEY = "ha_config_auditor.resource_owner"


def versioned_card_url() -> str:
    """Return the cache-busting URL of the bundled card."""
    return f"{CARD_URL}?v={VERSION}"


async def async_register_static(hass: HomeAssistant) -> None:
    """Serve custom_components/ha_config_auditor/www once per HA run."""
    if hass.data.get(DATA_STATIC):
        return
    www = Path(__file__).parent / "www"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL_BASE, str(www), cache_headers=False)]
    )
    hass.data[DATA_STATIC] = True


def _resources(hass: HomeAssistant) -> Any | None:
    lovelace = hass.data.get("lovelace")
    if lovelace is None:
        return None
    return getattr(lovelace, "resources", None) or (
        lovelace.get("resources") if isinstance(lovelace, dict) else None
    )


def _lovelace_mode(hass: HomeAssistant) -> str | None:
    lovelace = hass.data.get("lovelace")
    if lovelace is None:
        return None
    for attr in ("resource_mode", "mode"):
        if (mode := getattr(lovelace, attr, None)) is not None:
            return mode
    return lovelace.get("mode") if isinstance(lovelace, dict) else None


def _is_ours(url: str) -> bool:
    return url.split("?", 1)[0] == CARD_URL


def _is_foreign_copy(url: str) -> bool:
    path = url.split("?", 1)[0]
    return path.rsplit("/", 1)[-1] == CARD_FILENAME and not _is_ours(url)


def _resource_store(hass: HomeAssistant) -> Store:
    if DATA_OWNED_RESOURCE not in hass.data:
        hass.data[DATA_OWNED_RESOURCE] = Store(hass, 1, RESOURCE_STORE_KEY)
    return hass.data[DATA_OWNED_RESOURCE]


def _resource_lock(hass: HomeAssistant) -> asyncio.Lock:
    if DATA_RESOURCE_LOCK not in hass.data:
        hass.data[DATA_RESOURCE_LOCK] = asyncio.Lock()
    return hass.data[DATA_RESOURCE_LOCK]


def _matching_owned(items: list[dict], record: Any) -> dict | None:
    if not isinstance(record, dict) or not isinstance(record.get("id"), str):
        return None
    urls = [record.get("url"), record.get("pending_url")]
    return next((item for item in items if item.get("id") == record["id"]
                 # Lovelace storage keeps the resource type as "type".
                 and item.get("type", item.get("res_type")) == "module" and item.get("url") in urls
                 and isinstance(item.get("url"), str) and _is_ours(item["url"])), None)


async def async_register_card(hass: HomeAssistant) -> str:
    """Register a card, managing only a resource with a durable ownership record."""
    url = versioned_card_url()
    resources = _resources(hass)
    if resources is not None and hasattr(resources, "async_create_item") and _lovelace_mode(hass) != "yaml":
        async with _resource_lock(hass):
            if not getattr(resources, "loaded", True):
                await resources.async_load()
                resources.loaded = True
            store = _resource_store(hass)
            try:
                record = await store.async_load()
            except Exception:
                _LOGGER.warning("Cannot read Config Auditor resource ownership; existing resources are preserved")
                return "existing_resource"
            items = list(resources.async_items())
            owned = _matching_owned(items, record)
            foreign = [item for item in items if _is_foreign_copy(item.get("url", ""))]
            if owned and not foreign:
                old_url = owned["url"]
                if old_url != url:
                    # Journal before mutation so either side of an interrupted
                    # update remains recognizable after a restart.
                    pending = {"id": owned["id"], "url": old_url, "pending_url": url}
                    try:
                        await store.async_save(pending)
                        if not _matching_owned(list(resources.async_items()), pending):
                            return "existing_resource"
                        await resources.async_update_item(owned["id"], {"res_type": "module", "url": url})
                    except Exception:
                        _LOGGER.warning("Config Auditor resource update could not be confirmed")
                        return "existing_resource"
                try:
                    await store.async_save({"id": owned["id"], "url": url})
                except Exception:
                    _LOGGER.warning("Config Auditor resource ownership update could not be confirmed")
                return "resource"
            legacy = [item for item in items if _is_ours(item.get("url", ""))
                      and item.get("type", item.get("res_type")) == "module"]
            if legacy and not foreign and not record:
                # Versions up to 6.1.3 created the resource at the integration's
                # own address without an ownership record. Only this
                # integration serves that address, so adopt it and keep the
                # version in its URL current; extra copies of it are removed.
                first, *rest = legacy
                try:
                    if first["url"] != url:
                        await resources.async_update_item(first["id"], {"res_type": "module", "url": url})
                    for item in rest:
                        await resources.async_delete_item(item["id"])
                    await store.async_save({"id": first["id"], "url": url})
                except Exception:
                    _LOGGER.warning("Config Auditor could not adopt its earlier dashboard resource")
                    return "existing_resource"
                return "resource"
            if foreign or any(_is_ours(item.get("url", "")) for item in items) or record:
                _LOGGER.warning("Config Auditor resource ownership is unconfirmed; preserve existing resources and update the URL manually if needed")
                return "existing_resource"
            created = await resources.async_create_item({"res_type": "module", "url": url})
            if isinstance(created, dict) and isinstance(created.get("id"), str):
                try:
                    await store.async_save({"id": created["id"], "url": url})
                except Exception:
                    _LOGGER.warning("Config Auditor resource ownership could not be saved; resource will be preserved")
            return "resource"
    frontend.add_extra_js_url(hass, url)
    hass.data[DATA_EXTRA_URL] = url
    return "extra_js_url"


def async_unregister_extra_card(hass: HomeAssistant) -> None:
    """Remove only the YAML module registered by this integration."""
    if url := hass.data.pop(DATA_EXTRA_URL, None):
        try:
            frontend.remove_extra_js_url(hass, url)
        except KeyError:
            pass


async def async_unregister_card(hass: HomeAssistant) -> None:
    """Remove only a resource whose persistent ownership and contents match."""
    async_unregister_extra_card(hass)
    resources = _resources(hass)
    if resources is None or not hasattr(resources, "async_delete_item"):
        return
    async with _resource_lock(hass):
        if not getattr(resources, "loaded", True):
            await resources.async_load()
            resources.loaded = True
        store = _resource_store(hass)
        try:
            record = await store.async_load()
        except Exception:
            _LOGGER.warning("Cannot read Config Auditor resource ownership; resource preserved")
            return
        owned = _matching_owned(list(resources.async_items()), record)
        if owned:
            await resources.async_delete_item(owned["id"])
        # Preserve evidence on mismatch; deletion and Store cleanup are separate
        # operations, so failure cannot make an unrelated resource owned.
        if owned:
            try:
                await store.async_remove()
            except Exception:
                _LOGGER.warning("Config Auditor resource ownership cleanup was not confirmed")


async def async_register_panel(hass: HomeAssistant) -> bool:
    """Add the admin-only sidebar panel unless the URL path is already taken."""
    panels = hass.data.get(frontend.DATA_PANELS, {})
    if PANEL_URL_PATH in panels:
        _LOGGER.info("Sidebar path /%s is already in use; not adding the Config Auditor panel", PANEL_URL_PATH)
        return False
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=CARD_ELEMENT,
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        module_url=versioned_card_url(),
        embed_iframe=False,
        require_admin=True,
        config={},
    )
    return True


def async_unregister_panel(hass: HomeAssistant) -> None:
    """Remove the sidebar panel this integration added (callers track ownership)."""
    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
