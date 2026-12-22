"""Serve the card and keep exactly one source of it, without asking anyone.

The card can come from two places: the integration's own copy and a Dashboard
(HACS plugin) download in ``www/community/ha-config-auditor``. The newer copy
serves the card; with the same version the integration's copy does. Only
resources at three exact paths are ever changed: the integration's own path,
``/hacsfiles/ha-config-auditor/ha-config-auditor.js`` and
``/local/community/ha-config-auditor/ha-config-auditor.js``. A copy anywhere
else belongs to the administrator and is left alone. YAML-managed resources are
never edited; there the integration only adds its module when no listed copy
can load. The sidebar panel imports the same module as the dashboards.

The resource the integration serves is remembered in Home Assistant's storage
(its ID and URL, journaled before every change), so a restart, a reload or an
interrupted update always finds the same entry; a resource that 6.1.3 or older
created at the integration's own address is taken over.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import os
from pathlib import Path
import re
from typing import Any

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CARD_FILENAME,
    CARD_URL,
    PANEL_ELEMENT,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
    STATIC_URL_BASE,
    VERSION,
)

_LOGGER = logging.getLogger(__name__)

DATA_STATIC = "ha_config_auditor_static_registered"
DATA_OWNED_RESOURCE = "ha_config_auditor_owned_resource"
DATA_RESOURCE_LOCK = "ha_config_auditor_resource_lock"
RESOURCE_STORE_KEY = "ha_config_auditor.resource_owner"

PLUGIN_DIRECTORY = "ha-config-auditor"
OWN_PATH = CARD_URL
HACS_PATH = f"/hacsfiles/{PLUGIN_DIRECTORY}/{CARD_FILENAME}"
COMMUNITY_PATH = f"/local/community/{PLUGIN_DIRECTORY}/{CARD_FILENAME}"
PLUGIN_PATHS = (HACS_PATH, COMMUNITY_PATH)
MANAGED_PATHS = (OWN_PATH, *PLUGIN_PATHS)
# Resource changes come in short bursts; one pass after the burst is enough,
# and it never runs inside the caller's own resource change.
RECONCILE_DELAY = 1.0
# YAML resources do not change at runtime, but the Dashboard download can be
# removed or downloaded again; its file is checked this often.
YAML_RECHECK_INTERVAL = timedelta(seconds=15)
_HEADER = re.compile(rb"ha-config-auditor v(\d+)\.(\d+)\.(\d+)\b")

INTEGRATION = "integration"
PLUGIN = "plugin"


def versioned_card_url() -> str:
    """Return the cache-busting URL of the bundled card."""
    return f"{CARD_URL}?v={VERSION}"


def _own_version() -> tuple[int, ...]:
    return tuple(int(part) for part in VERSION.split("."))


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
    if isinstance(lovelace, dict):
        return lovelace.get("resource_mode") or lovelace.get("mode")
    return None


def _path(url: Any) -> str:
    return url.split("?", 1)[0] if isinstance(url, str) else ""


def _is_copy(url: Any) -> bool:
    return _path(url).rsplit("/", 1)[-1] == CARD_FILENAME


def _is_ours(url: Any) -> bool:
    return _path(url) == OWN_PATH


def _resource_store(hass: HomeAssistant) -> Store:
    if DATA_OWNED_RESOURCE not in hass.data:
        hass.data[DATA_OWNED_RESOURCE] = Store(hass, 1, RESOURCE_STORE_KEY)
    return hass.data[DATA_OWNED_RESOURCE]


def _resource_lock(hass: HomeAssistant) -> asyncio.Lock:
    if DATA_RESOURCE_LOCK not in hass.data:
        hass.data[DATA_RESOURCE_LOCK] = asyncio.Lock()
    return hass.data[DATA_RESOURCE_LOCK]


async def _async_ensure_loaded(resources: Any) -> None:
    if not getattr(resources, "loaded", True):
        await resources.async_load()
        resources.loaded = True


def _components(hass: HomeAssistant) -> Any:
    return getattr(getattr(hass, "config", None), "components", None) or ()


def _plugin_file(hass: HomeAssistant) -> str:
    return hass.config.path("www", "community", PLUGIN_DIRECTORY, CARD_FILENAME)


def _read_plugin_version(path: str) -> tuple[int, ...] | None:
    """None when the Dashboard download is absent, () when its version is unknown."""
    try:
        with open(path, "rb") as file:
            first = file.readline(512)
    except OSError:
        return None
    match = _HEADER.search(first)
    return tuple(int(part) for part in match.groups()) if match else ()


async def async_plugin_version(hass: HomeAssistant) -> tuple[int, ...] | None:
    """Version in the first line of the Dashboard download's card file."""
    return await hass.async_add_executor_job(_read_plugin_version, _plugin_file(hass))


def _winner(plugin_version: tuple[int, ...] | None) -> str:
    """The newer copy wins; the same (or an unreadable) version goes to the integration."""
    if plugin_version and plugin_version > _own_version():
        return PLUGIN
    return INTEGRATION


def _plugin_url(hass: HomeAssistant, plugin_version: tuple[int, ...] | None) -> str:
    # HACS serves /hacsfiles; Home Assistant's own catalog uses /local/community.
    # Either keeps managing a resource under its path on its next update.
    base = HACS_PATH if "hacs" in _components(hass) else COMMUNITY_PATH
    version = ".".join(str(part) for part in plugin_version) if plugin_version else VERSION
    return f"{base}?v={version}"


def _extra_modules(hass: HomeAssistant) -> Any:
    extra_modules = hass.data.get(frontend.DATA_EXTRA_MODULE_URL)
    return getattr(extra_modules, "urls", extra_modules) or ()


def _foreign_copies(hass: HomeAssistant, items: list[dict], receipt: dict) -> list[str]:
    """Copies the integration never changes: other paths and frontend extra modules."""
    urls = [url for url in _extra_modules(hass) if url != receipt.get("extra_url")]
    urls.extend(item.get("url", "") for item in items if _path(item.get("url", "")) not in MANAGED_PATHS)
    return [url for url in urls if _is_copy(url)]


def _served_file(hass: HomeAssistant, path: str) -> str | None:
    """The file behind a /local or /hacsfiles path, or None for any other path."""
    for prefix, base in (("/hacsfiles/", ("www", "community")), ("/local/", ("www",))):
        if path.startswith(prefix):
            return hass.config.path(*base, *path[len(prefix):].split("/"))
    return None


def new_receipt(hass: HomeAssistant) -> dict:
    """What one loaded config entry added and follows."""
    return {"extra_url": None, "card_url": versioned_card_url(), "panel": None,
            "lock": _resource_lock(hass), "closed": False, "pending": None, "unsubscribe": []}


async def async_reconcile_card(hass: HomeAssistant, receipt: dict) -> str:
    """Make the card load from exactly one source; safe to call any number of times."""
    async with receipt["lock"]:
        if receipt["closed"]:
            return "unavailable"
        resources = _resources(hass)
        if resources is None:
            result = _set_extra(hass, receipt, True)
        elif _lovelace_mode(hass) == "yaml":
            result = await _async_reconcile_yaml(hass, receipt, resources)
        else:
            await _async_ensure_loaded(resources)
            if receipt["closed"]:
                return "unavailable"
            result = await _async_reconcile_storage(hass, receipt, resources)
        if result != "unavailable":
            _sync_panel(hass, receipt)
        return result


def _set_extra(hass: HomeAssistant, receipt: dict, wanted: bool) -> str:
    """Add or remove only the module URL this runtime owns (YAML, or no resources)."""
    if wanted and not receipt["extra_url"]:
        receipt["extra_url"] = versioned_card_url()
        frontend.add_extra_js_url(hass, receipt["extra_url"])
    elif not wanted and receipt["extra_url"]:
        if receipt["extra_url"] in _extra_modules(hass):
            frontend.remove_extra_js_url(hass, receipt["extra_url"])
        receipt["extra_url"] = None
    receipt["card_url"] = receipt["extra_url"] or versioned_card_url()
    return "extra_module" if receipt["extra_url"] else "existing_resource"


def _listed_copy_loads(url: str, files: dict[str, str | None]) -> bool:
    """A YAML copy loads when it is the integration's or its file is on disk."""
    if _is_ours(url):
        return True
    path = files.get(url)
    return path is None or os.path.isfile(path)


async def _async_reconcile_yaml(hass: HomeAssistant, receipt: dict, resources: Any) -> str:
    """Never edit YAML; add the module only when no listed copy can load."""
    copies = [item.get("url", "") for item in resources.async_items() or ()
              if _is_copy(item.get("url", ""))]
    copies += _foreign_copies(hass, [], receipt)
    files = {url: _served_file(hass, _path(url)) for url in copies}
    working = await hass.async_add_executor_job(
        lambda: [url for url in copies if _listed_copy_loads(url, files)])
    if receipt["closed"]:
        return "unavailable"
    result = _set_extra(hass, receipt, not working)
    managed = [url for url in working if _path(url) in MANAGED_PATHS]
    if managed:
        receipt["card_url"] = managed[0]
    if len(working) > 1:
        _LOGGER.debug("Config Auditor card is listed more than once: %s", working)
    return result


async def _point(store: Store, resources: Any, item: dict, url: str) -> bool:
    """Point ``item`` at ``url`` in place; the ownership record follows it, journaled.

    The record is saved before the change, so either side of an interrupted
    update is recognised after a restart. Nothing changes when the journal
    cannot be saved or the resource changed meanwhile.
    """
    old_url = item.get("url")
    if old_url != url:
        try:
            await store.async_save({"id": item["id"], "url": old_url, "pending_url": url})
            current = next((x for x in resources.async_items() if x.get("id") == item["id"]), None)
            if current is None or current.get("url") not in (old_url, url):
                return False
            await resources.async_update_item(item["id"], {"res_type": "module", "url": url})
        except Exception:  # noqa: BLE001 - the next start or change tries again
            _LOGGER.warning("Config Auditor resource update could not be confirmed")
            return False
    try:
        await store.async_save({"id": item["id"], "url": url})
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Config Auditor resource ownership update could not be confirmed")
    return True


async def _async_forget(store: Store) -> None:
    try:
        await store.async_remove()
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Config Auditor resource ownership cleanup was not confirmed")


def _recorded_id(record: Any) -> str | None:
    return record.get("id") if isinstance(record, dict) and isinstance(record.get("id"), str) else None


async def _async_reconcile_storage(hass: HomeAssistant, receipt: dict, resources: Any) -> str:
    plugin_version = await async_plugin_version(hass)
    if receipt["closed"]:
        return "unavailable"
    # In storage mode one dashboard resource serves the card, never a module.
    _set_extra(hass, receipt, False)
    store = _resource_store(hass)
    try:
        record = await store.async_load()
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Cannot read Config Auditor resource ownership; existing resources are preserved")
        return "existing_resource"
    items = list(resources.async_items())
    # The recorded resource comes first, so restarts and reloads keep its ID.
    recorded = _recorded_id(record)
    managed = sorted((item for item in items if _path(item.get("url", "")) in MANAGED_PATHS),
                     key=lambda item: item.get("id") != recorded)
    foreign = _foreign_copies(hass, items, receipt)
    if foreign:
        _LOGGER.debug("Config Auditor card copies left as they are: %s", foreign)
    winner = _winner(plugin_version)
    if winner == PLUGIN:
        preferred = HACS_PATH if "hacs" in _components(hass) else COMMUNITY_PATH
        plugin_items = sorted((item for item in managed if _path(item["url"]) in PLUGIN_PATHS),
                              key=lambda item: _path(item["url"]) != preferred)
        if plugin_items:
            keep, target = plugin_items[0], plugin_items[0]["url"]  # HACS keeps managing it
        else:
            keep, target = (managed[0] if managed else None), _plugin_url(hass, plugin_version)
    else:
        own = [item for item in managed if _is_ours(item["url"])]
        keep, target = (own[0] if own else managed[0] if managed else None), versioned_card_url()
    if keep is None and foreign:
        # The administrator's own copy loads the card; adding one would load it twice.
        receipt["card_url"] = versioned_card_url()
        return "foreign_resource"
    if keep is None:
        created = await resources.async_create_item({"res_type": "module", "url": target})
        if isinstance(created, dict) and isinstance(created.get("id"), str):
            # Removed again only if the setup that added it fails.
            receipt["created_resource"] = (created["id"], target)
        if winner == INTEGRATION and isinstance(created, dict) and isinstance(created.get("id"), str):
            try:
                await store.async_save({"id": created["id"], "url": target})
            except Exception:  # noqa: BLE001 - the next start adopts it
                _LOGGER.warning("Config Auditor resource ownership could not be saved")
    elif keep["url"] != target or (winner == INTEGRATION and record != {"id": keep["id"], "url": target}):
        # In place: the resource keeps its ID, so dashboards never lose the card.
        if not await _point(store, resources, keep, target):
            receipt["card_url"] = keep["url"]
            return "existing_resource"
    for item in managed:
        if keep is None or item["id"] != keep["id"]:
            await resources.async_delete_item(item["id"])
    if winner == PLUGIN and record is not None:
        # HACS (or Home Assistant's catalog) manages the remaining resource.
        await _async_forget(store)
    receipt["card_url"] = target
    return winner


def _sync_panel(hass: HomeAssistant, receipt: dict) -> None:
    """Let the sidebar panel import the card module the dashboards load."""
    panel = receipt.get("panel")
    if panel is None or hass.data.get(frontend.DATA_PANELS, {}).get(PANEL_URL_PATH) is not panel:
        return
    custom = panel.config.get("_panel_custom") if isinstance(panel.config, dict) else None
    url = receipt.get("card_url") or versioned_card_url()
    if isinstance(custom, dict) and custom.get("module_url") != url:
        custom["module_url"] = url


def _schedule(hass: HomeAssistant, receipt: dict) -> None:
    if receipt["closed"] or receipt.get("pending"):
        return

    async def run() -> None:
        await asyncio.sleep(RECONCILE_DELAY)
        receipt["pending"] = None
        try:
            await async_reconcile_card(hass, receipt)
        except Exception:  # noqa: BLE001 - the next change or start tries again
            _LOGGER.warning("Config Auditor card resource could not be updated", exc_info=True)

    receipt["pending"] = hass.async_create_background_task(run(), "ha_config_auditor card source")


def _watch(hass: HomeAssistant, receipt: dict) -> None:
    """Follow Dashboard downloads being removed, updated or downloaded again."""
    resources = _resources(hass)
    if resources is None:
        return
    if _lovelace_mode(hass) == "yaml":
        @callback
        def recheck(_now: Any) -> None:
            _schedule(hass, receipt)

        receipt["unsubscribe"].append(async_track_time_interval(hass, recheck, YAML_RECHECK_INTERVAL))
    elif hasattr(resources, "async_add_change_set_listener"):
        async def changed(_change_set: Any) -> None:
            # Never change resources inside the caller's notification (it may
            # still iterate them); the pass runs after the burst instead.
            _schedule(hass, receipt)

        receipt["unsubscribe"].append(resources.async_add_change_set_listener(changed))


async def async_remove_card_resources(hass: HomeAssistant) -> str | None:
    """Integration removed or disabled: hand its resource back to the Dashboard download.

    With the download on disk the integration's resource is pointed at it in
    place; without it the resource is removed, since its static path is gone
    after the next restart. Other resources are not touched; YAML is never
    edited. The ownership record goes too, so a later installation starts clean.
    """
    store = _resource_store(hass)
    resources = _resources(hass)
    if (resources is None or _lovelace_mode(hass) == "yaml"
            or not hasattr(resources, "async_delete_item")):
        await _async_forget(store)
        return None
    async with _resource_lock(hass):
        await _async_ensure_loaded(resources)
        try:
            recorded = _recorded_id(await store.async_load())
        except Exception:  # noqa: BLE001
            recorded = None
        items = list(resources.async_items())
        own = sorted((item for item in items if _is_ours(item.get("url", ""))),
                     key=lambda item: item.get("id") != recorded)
        result = None
        if own:
            result = "removed"
            plugin_version = await async_plugin_version(hass)
            if plugin_version is not None and not any(
                    _path(item.get("url", "")) in PLUGIN_PATHS for item in items):
                await resources.async_update_item(
                    own[0]["id"], {"res_type": "module", "url": _plugin_url(hass, plugin_version)})
                own, result = own[1:], PLUGIN
            for item in own:
                await resources.async_delete_item(item["id"])
        await _async_forget(store)
        return result


async def async_register(hass: HomeAssistant, show_panel: bool) -> dict:
    """Settle the card source, follow later resource changes and add the panel."""
    receipt = new_receipt(hass)
    try:
        receipt["result"] = await async_reconcile_card(hass, receipt)
        _watch(hass, receipt)
        if show_panel:
            receipt["panel"] = await async_register_panel(hass, receipt["card_url"])
    except BaseException:
        await async_discard(hass, receipt)
        raise
    return receipt


async def async_discard(hass: HomeAssistant, receipt: dict | None) -> None:
    """After a failed setup: also remove the resource that attempt added.

    Resources that existed before stay, as does one changed since.
    """
    if receipt is None:
        return
    await async_unregister(hass, receipt)
    created = receipt.pop("created_resource", None)
    resources = _resources(hass)
    if created is None or resources is None:
        return
    resource_id, url = created
    async with receipt["lock"]:
        if not any(item.get("id") == resource_id and item.get("url") == url
                   for item in resources.async_items()):
            return
        await resources.async_delete_item(resource_id)
        store = _resource_store(hass)
        try:
            if _recorded_id(await store.async_load()) == resource_id:
                await _async_forget(store)
        except Exception:  # noqa: BLE001 - the next start adopts or recreates
            _LOGGER.warning("Config Auditor resource ownership cleanup was not confirmed")


async def async_unregister(hass: HomeAssistant, receipt: dict | None) -> None:
    """Stop following changes and remove only what this runtime added.

    Resources stay: unloading also happens on every reload and options change.
    """
    if receipt is None:
        return
    receipt["closed"] = True
    unsubscribe = receipt.get("unsubscribe") or []
    while unsubscribe:
        unsubscribe.pop()()
    pending = receipt.get("pending")
    if pending is not None and not pending.done():
        pending.cancel()
    async with receipt["lock"]:
        url = receipt.get("extra_url")
        if url and url in _extra_modules(hass):
            try:
                frontend.remove_extra_js_url(hass, url)
            except KeyError:
                pass
        receipt["extra_url"] = None
        panel = receipt.get("panel")
        if panel is not None and hass.data.get(frontend.DATA_PANELS, {}).get(PANEL_URL_PATH) is panel:
            frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
        receipt["panel"] = None


async def async_register_panel(hass: HomeAssistant, module_url: str) -> Any | None:
    """Add the admin-only sidebar panel unless the URL path is already taken.

    Returns the panel added, so only that one is removed again.
    """
    panels = hass.data.get(frontend.DATA_PANELS, {})
    if PANEL_URL_PATH in panels:
        _LOGGER.info("Sidebar path /%s is already in use; not adding the Config Auditor panel", PANEL_URL_PATH)
        return None
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        module_url=module_url,
        embed_iframe=False,
        require_admin=True,
        config={},
    )
    return hass.data.get(frontend.DATA_PANELS, {}).get(PANEL_URL_PATH)
