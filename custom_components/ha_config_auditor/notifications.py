"""Problem notifications out of the box (6.2.6).

After every audit (at start-up, every 12 hours, from the panel, the Run audit
button or the ``run_audit`` action) Config Auditor compares the failed checks
with the ones it already announced. When a new error appears it creates one
Home Assistant notification (fixed ID, so there is never more than one) and,
optionally, sends the same text to notify services chosen in the options. The
notification disappears by itself when an audit shows no errors any more.

The announced checks are kept in a small Store, so phones never get the same
ongoing problem twice. Home Assistant forgets its notifications when it
restarts: the first audit afterwards quietly shows the problems that are still
open. When some problems are solved and none is new, the notification is
rewritten quietly with the ones that remain. A notification the user closed
stays closed until there is a new problem. A check that could not run (or an
incomplete check) proves nothing: it neither announces nor resolves anything.
Warnings work the same way but are off by default.

Notify services are called in the background, each with a time limit, so a
phone that does not answer never holds up an audit.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
import logging
from pathlib import Path
import shutil
from typing import Any

from homeassistant.helpers.storage import Store

from .confirmed_store import DiskStore, async_save_confirmed
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORE_KEY = f"{DOMAIN}.notifications"
STORE_VERSION = 1

LEVELS = ("fail", "warning")
CONF_NOTIFY = {"fail": "notify_errors", "warning": "notify_warnings"}
DEFAULT_NOTIFY = {"fail": True, "warning": False}
CONF_NOTIFY_SERVICES = "notify_services"
CONF_SEND_TEST = "send_test_notification"
NOTIFICATION_ID = {"fail": f"{DOMAIN}_errors", "warning": f"{DOMAIN}_warnings"}
TEST_NOTIFICATION_ID = f"{DOMAIN}_notification_test"
MAX_LISTED = 5
SEND_TIMEOUT = 30
# hass.data: {level: (title, message)} of the notifications this integration put
# on screen. Survives a reload of the integration, gone with a restart of HA.
SHOWN = f"{DOMAIN}_shown_notifications"
# hass.data: notify services that are getting, or got, the one message about everything
# open. Survives a reload that comes before the memory could be written.
SUMMARY_SENT = f"{DOMAIN}_summary_sent"

TEXT = {
    "en": {
        "fail": (
            "Config Auditor: {new} new configuration {new_errors}",
            "The audit found {new} new {new_errors}; {total} {total_errors} in total now.\n\n{items}\n\n"
            "What to do: {open} to see the cause and the "
            "suggested fix for each check. This notification disappears by itself after an audit finds "
            "no errors."),
        "warning": (
            "Config Auditor: {new} new {new_warnings}",
            "The audit found {new} new {new_warnings}; {total} {total_warnings} in total now.\n\n{items}\n\n"
            "What to do: {open} to see the details. This "
            "notification disappears by itself after an audit finds no warnings."),
        "fail_open": (
            "Config Auditor: {total} configuration {total_errors}",
            "{total} configuration {total_errors} {remain}.\n\n{items}\n\n"
            "What to do: {open} to see the cause and the "
            "suggested fix for each check. This notification disappears by itself after an audit finds "
            "no errors."),
        "warning_open": (
            "Config Auditor: {total} {total_warnings}",
            "{total} {total_warnings} {remain}.\n\n{items}\n\n"
            "What to do: {open} to see the details. This "
            "notification disappears by itself after an audit finds no warnings."),
        "test": (
            "Config Auditor: test notification",
            "Notifications work. This is where Config Auditor reports new configuration errors found by an audit."),
        "more": "… and {count} more",
        "unchecked": "- reported before, could not be checked this time: {count}",
        "panel": "open Config Auditor in the sidebar (administrators)",
        "card": "open a dashboard with the Config Auditor card (administrators)",
    },
    "pl": {
        "fail": (
            "Config Auditor: nowe błędy konfiguracji ({new})",
            "Audyt znalazł nowe błędy: {new}; razem błędów teraz: {total}.\n\n{items}\n\n"
            "Co zrobić: {open}, aby zobaczyć przyczynę "
            "i proponowaną poprawkę dla każdego sprawdzenia. To powiadomienie zniknie samo, gdy audyt "
            "nie znajdzie żadnego błędu."),
        "warning": (
            "Config Auditor: nowe ostrzeżenia ({new})",
            "Audyt znalazł nowe ostrzeżenia: {new}; razem ostrzeżeń teraz: {total}.\n\n{items}\n\n"
            "Co zrobić: {open}, aby zobaczyć szczegóły. "
            "To powiadomienie zniknie samo, gdy audyt nie znajdzie żadnego ostrzeżenia."),
        "fail_open": (
            "Config Auditor: błędy konfiguracji ({total})",
            "Błędy konfiguracji, które nadal trwają: {total}.\n\n{items}\n\n"
            "Co zrobić: {open}, aby zobaczyć przyczynę "
            "i proponowaną poprawkę dla każdego sprawdzenia. To powiadomienie zniknie samo, gdy audyt "
            "nie znajdzie żadnego błędu."),
        "warning_open": (
            "Config Auditor: ostrzeżenia ({total})",
            "Ostrzeżenia, które nadal trwają: {total}.\n\n{items}\n\n"
            "Co zrobić: {open}, aby zobaczyć szczegóły. "
            "To powiadomienie zniknie samo, gdy audyt nie znajdzie żadnego ostrzeżenia."),
        "test": (
            "Config Auditor: powiadomienie testowe",
            "Powiadomienia działają. Tak Config Auditor zgłosi nowe błędy konfiguracji znalezione przez audyt."),
        "more": "… i jeszcze {count}",
        "unchecked": "- zgłoszone wcześniej, tym razem nie udało się sprawdzić: {count}",
        "panel": "otwórz Config Auditor w pasku bocznym (administratorzy)",
        "card": "otwórz pulpit z kartą Config Auditor (administratorzy)",
    },
}


# The audit writes its titles in English. The same names as in Repairs (6.2.7).
CHECKS_PL = {
    "auth_legacy_api_password": "Włączone logowanie hasłem API (legacy)",
    "auth_trusted_networks": "Włączone logowanie z zaufanych sieci",
    "auth_admin_mfa": "Administratorzy bez uwierzytelniania dwuskładnikowego",
    "http_transport": "Zewnętrzny adres URL używa zwykłego HTTP",
    "http_trusted_proxies": "Zbyt wiele adresów jest zaufanych jako proxy",
    "http_ip_ban": "Nieudane logowania nie prowadzą do blokady IP",
    "yaml_plaintext_secrets": "Sekrety zapisane wprost w YAML",
}


def _titles(details: dict[str, Any], lang: str) -> dict[str, str]:
    titles = details["titles"]
    return {item: CHECKS_PL.get(item, title) for item, title in titles.items()} if lang == "pl" else titles


def language(hass) -> str:
    return "pl" if str(getattr(hass.config, "language", "") or "").lower().startswith("pl") else "en"


def notification_config(options: Any) -> dict[str, Any]:
    """Effective settings from the entry options: errors on, warnings off out of the box."""
    options = options if isinstance(options, dict) or hasattr(options, "get") else {}
    levels = {}
    for level in LEVELS:
        value = options.get(CONF_NOTIFY[level], DEFAULT_NOTIFY[level])
        levels[level] = value if isinstance(value, bool) else DEFAULT_NOTIFY[level]
    services = options.get(CONF_NOTIFY_SERVICES)
    services = (sorted({item for item in services if isinstance(item, str) and item})
                if isinstance(services, (list, tuple)) else [])
    return {"levels": levels, "notify_services": services}


def _complete(finding: dict) -> bool:
    evidence = finding.get("evidence")
    return not (isinstance(evidence, dict) and evidence.get("complete") is False)


def evaluate(report: dict, announced: dict[str, set[str]]) -> dict[str, dict[str, Any]]:
    """Per level: {"active": ids still open, "new": new ids, "titles": {id: title}, "total": n}.

    A finding stays remembered unless the report proves it resolved: the same
    check passed, or the whole report is complete and does not list it.
    """
    findings = [f for f in report.get("findings", []) if isinstance(f, dict) and isinstance(f.get("id"), str)]
    complete = all(f.get("status") != "skipped" and _complete(f) for f in findings)
    resolved = {f["id"] for f in findings if f.get("status") in ("pass", "info") and _complete(f)}
    result = {}
    for level in LEVELS:
        current = {f["id"]: str(f.get("title") or f["id"]) for f in findings if f.get("status") == level}
        kept = {item for item in announced.get(level, set())
                if item not in current and not complete and item not in resolved}
        new = sorted(set(current) - announced.get(level, set()))
        result[level] = {"active": set(current) | kept, "new": new, "titles": current, "total": len(current)}
    return result


def _counted(values: dict[str, Any]) -> dict[str, Any]:
    """English singular or plural next to each count: "1 error", "2 errors" (6.2.6)."""
    total = values["total"]
    words = {"total_errors": "error" if total == 1 else "errors", "total_warnings": "warning" if total == 1 else "warnings",
             "remain": "remains" if total == 1 else "remain"}
    if "new" in values:
        words.update(new_errors="error" if values["new"] == 1 else "errors",
                     new_warnings="warning" if values["new"] == 1 else "warnings")
    return {**values, **words}


def texts(level: str, details: dict[str, Any], lang: str, *, panel: bool = True) -> tuple[str, str]:
    words = TEXT[lang]
    title, message = words[level]
    new, names = details["new"], _titles(details, lang)
    lines = [f"- {names.get(item, item)}" for item in new[:MAX_LISTED]]
    if len(new) > MAX_LISTED:
        lines.append(words["more"].format(count=len(new) - MAX_LISTED))
    values = _counted({"new": len(new), "total": details["total"], "items": "\n".join(lines),
                       "open": words["panel" if panel else "card"]})
    return title.format(**values), message.format(**values)


def open_texts(level: str, details: dict[str, Any], lang: str, *, panel: bool = True) -> tuple[str, str]:
    """Title and message for the problems of a level still open (none of them new)."""
    words = TEXT[lang]
    title, message = words[f"{level}_open"]
    names = _titles(details, lang)
    titles = sorted((names[item] for item in details["active"] if item in names),
                    key=lambda text: (text.casefold(), text))
    # Reported before and not proven solved, but this audit could not repeat the check.
    unchecked = len(details["active"]) - len(titles)
    lines = [f"- {text}" for text in titles[:MAX_LISTED]]
    if len(titles) > MAX_LISTED:
        lines.append(words["more"].format(count=len(titles) - MAX_LISTED))
    if unchecked:
        lines.append(words["unchecked"].format(count=unchecked))
    values = _counted({"total": len(details["active"]), "items": "\n".join(lines),
                       "open": words["panel" if panel else "card"]})
    return title.format(**values), message.format(**values)


def _persistent():
    from homeassistant.components import persistent_notification  # noqa: PLC0415

    return persistent_notification


def _on_screen(hass, level: str) -> bool:
    try:
        return NOTIFICATION_ID[level] in _persistent()._async_get_or_create_notifications(hass)
    except Exception:  # noqa: BLE001 - internal helper; without it nothing counts as closed
        return True


def _show(hass, level: str, title: str, message: str) -> None:
    hass.data.setdefault(SHOWN, {})[level] = (title, message)
    _persistent().async_create(hass, message, title=title, notification_id=NOTIFICATION_ID[level])


def _levels(value: Any) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {level: set() for level in LEVELS}
    for level in LEVELS:
        items = value.get(level) if isinstance(value, dict) else None
        if isinstance(items, list):
            result[level] = {item for item in items if isinstance(item, str) and item}
    return result


def _clean_memory(data: Any) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """(announced, closed by the user) from the stored memory.

    {"version": 1, "announced": {"fail": [ids], "warning": [ids]}} and, only
    when a notification was closed, "dismissed" in the same shape (6.2.7).
    """
    if not isinstance(data, dict) or data.get("version") != STORE_VERSION:
        return _levels(None), _levels(None)
    announced, dismissed = _levels(data.get("announced")), _levels(data.get("dismissed"))
    return announced, {level: dismissed[level] & announced[level] for level in LEVELS}


async def _async_call(hass, service: str, title: str, message: str) -> str | None:
    """None when the service took the message, otherwise what went wrong."""
    try:
        async with asyncio.timeout(SEND_TIMEOUT):
            await hass.services.async_call("notify", service, {"title": title, "message": message}, blocking=True)
    except TimeoutError:
        return "no answer"
    except Exception as err:  # noqa: BLE001 - one phone must not stop the others
        return str(err) or type(err).__name__
    return None


async def async_send(hass, title: str, message: str, services: list[str]) -> dict[str, list[str]]:
    """Every chosen notify service at the same time; one failing phone never stops the others."""
    names = []
    for service in services:
        if hass.services.has_service("notify", service):
            names.append(service)
        else:
            _LOGGER.warning("Config Auditor: notify.%s is not available; skipped", service)
    errors = dict(zip(names, await asyncio.gather(*(_async_call(hass, name, title, message) for name in names))))
    for service, error in errors.items():
        if error is not None:
            _LOGGER.warning("Config Auditor: could not send to notify.%s: %s", service, error)
    return {
        "delivered": [f"notify.{name}" for name in services if name in errors and errors[name] is None],
        "skipped": [f"notify.{name}" for name in services if name not in errors or errors[name] is not None],
    }


async def async_send_test(hass, config: dict) -> dict:
    title, message = TEXT[language(hass)]["test"]
    _persistent().async_create(hass, message, title=title, notification_id=TEST_NOTIFICATION_ID)
    sent = await async_send(hass, title, message, config["notify_services"])
    return {"delivered": ["persistent_notification", *sent["delivered"]], "skipped": sent["skipped"]}


def dismiss(hass, level: str) -> None:
    """Take a notification down. The mark goes first: this is not the user closing it."""
    hass.data.get(SHOWN, {}).pop(level, None)
    _persistent().async_dismiss(hass, NOTIFICATION_ID[level])


def _valid_memory(data: Any) -> bool:
    if not isinstance(data, dict) or data.get("version") != STORE_VERSION:
        return False
    return all(
        isinstance(levels, dict) and all(isinstance(items, list) for items in levels.values())
        for levels in (data.get("announced"), data.get("dismissed", {}))) and isinstance(data.get("summary", []), list)


def _keep_damaged(path: str) -> bool:
    """True for a memory file that cannot be understood; a .corrupt copy of it is kept."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return False
    try:
        stored = json.loads(raw)
        if stored == {}:
            return False
        if stored["version"] == STORE_VERSION and stored["key"] == STORE_KEY and _valid_memory(stored["data"]):
            return False
    except (ValueError, KeyError, TypeError):
        pass
    if not any(copy.read_bytes() == raw for copy in Path(path).parent.glob(f"{STORE_KEY}.corrupt*")):
        kept = Path(f"{path}.corrupt.{datetime.now(UTC).isoformat()}")
        try:
            shutil.copy2(path, kept)
        except OSError:
            kept.unlink(missing_ok=True)  # e.g. a full disk: no half copies
            raise
    return True


class NotificationStore(DiskStore):
    """A damaged memory file is copied aside before anything may replace it."""

    # Set while it is not certain that a damaged file has its copy.
    _uncopied = True

    async def _check_file(self) -> bool:
        self._uncopied = True
        damaged = await self.hass.async_add_executor_job(_keep_damaged, self.path)
        self._uncopied = False
        return damaged

    async def async_load(self) -> Any:
        # self._data: a write that has not reached the disk yet (Home Assistant is stopping).
        if self._data is None and await self._check_file():
            raise ValueError("damaged notification memory; a .corrupt copy is kept")
        return await super().async_load()

    async def async_save(self, data: Any) -> None:
        if self._uncopied:
            await self._check_file()  # raises when the copy cannot be made: the file stays
        await super().async_save(data)


def notification_store(hass) -> Store:
    return NotificationStore(hass, STORE_VERSION, STORE_KEY, private=True, atomic_writes=True)


class ProblemNotifier:
    """Announces new problems once; one evaluation at a time."""

    def __init__(self, hass, options, store: Store | None = None, *, panel: bool = True) -> None:
        self.hass = hass
        self._store = store or notification_store(hass)
        self._panel = panel
        self.config = notification_config(options)
        self._announced: dict[str, set[str]] = {level: set() for level in LEVELS}
        # Problems on a notification the user closed; shown again only with a new one.
        self._dismissed: dict[str, set[str]] = {level: set() for level in LEVELS}
        self._saved: Any = None
        self._active = True
        # Set when the memory was lost: what is open is not new, but may have never reached the phones.
        self._quiet = False
        # Notify services that still have to get one message about everything open. The memory
        # keeps them until it is delivered, also when a phone registers only after a restart.
        # It is sent once the memory is saved: sent earlier, it would be repeated after every
        # restart until a save works.
        self._summary: set[str] = set()
        self._unsubscribe = None
        self._lock, self._save_lock = asyncio.Lock(), asyncio.Lock()

    async def async_load(self) -> None:
        try:
            data = await self._store.async_load()
            if data is not None and not _valid_memory(data):
                raise ValueError("unexpected notification memory")
        except Exception as err:  # noqa: BLE001 - open problems are shown again, phones are told once
            _LOGGER.warning("Config Auditor: notification memory unreadable (%s); starting empty, "
                            "phones get one message about what is open", err)
            data, self._quiet = None, True
            self._summary = set(self.config["notify_services"])
            self.hass.data.pop(SUMMARY_SENT, None)
        # {} is never a saved memory, so a damaged file is replaced after the next audit.
        self._saved = {} if self._quiet else data
        self._announced, self._dismissed = _clean_memory(data)
        if data:
            self._summary = {item for item in data.get("summary", []) if item in self.config["notify_services"]}

    def async_listen(self) -> None:
        """Notice when the user closes a notification, so a restart does not bring it back."""
        from homeassistant.core import callback  # noqa: PLC0415

        @callback
        def _changed(update_type, notifications) -> None:
            if getattr(update_type, "value", update_type) != "removed":
                return
            closed = [level for level in LEVELS if NOTIFICATION_ID[level] in notifications and self._closed(level)]
            if closed:
                # At once: a restart may come before the next audit.
                self.hass.async_create_task(self._save(), f"{DOMAIN}_notification_closed")

        self._unsubscribe = _persistent().async_register_callback(self.hass, _changed)

    async def async_stop(self) -> None:
        """Unloaded: nothing is shown or stored any more once this returns."""
        self._active = False
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        async with self._lock, self._save_lock:
            pass

    def _closed(self, level: str) -> bool:
        """True when our notification was on screen and somebody closed it."""
        shown = self.hass.data.get(SHOWN, {})
        if level not in shown or self.hass.is_stopping:
            return False
        shown.pop(level)
        self._dismissed[level] = set(self._announced[level])
        return True

    @property
    def announced(self) -> dict[str, list[str]]:
        return {level: sorted(items) for level, items in self._announced.items()}

    async def _save(self) -> bool:
        """Whether the disk has the current memory."""
        if not self._active:
            return False
        async with self._save_lock:
            memory: dict[str, Any] = {"version": STORE_VERSION, "announced": self.announced}
            if any(self._dismissed.values()):
                memory["dismissed"] = {level: sorted(items) for level, items in self._dismissed.items()}
            if self._summary:
                memory["summary"] = sorted(self._summary)
            if memory == self._saved or (self._saved is None and not any(self._announced.values())):
                return True
            try:
                # Read back: the Store only logs a write error, and what is not on disk is tried again (6.2.7).
                await async_save_confirmed(self._store, memory)
                self._saved = memory
                return True
            except Exception:  # noqa: BLE001 - e.g. a full disk; the message matters more
                _LOGGER.warning("Config Auditor: notification memory could not be stored", exc_info=True)
                return False

    async def async_evaluate(self, report: dict) -> list[str]:
        """Announce new problems of an audit; never raises. Returns the levels announced."""
        try:
            return await self._async_evaluate(report)
        except Exception:  # noqa: BLE001 - a notification must never break the audit
            _LOGGER.exception("Config Auditor notification check failed")
            return []

    async def _async_evaluate(self, report: dict) -> list[str]:
        async with self._lock:
            if not self._active:
                return []
            results = evaluate(report, self._announced)
            before = self.announced
            lang = language(self.hass)
            messages = []
            for level in LEVELS:
                details = results[level]
                if not _on_screen(self.hass, level):
                    self._closed(level)  # closed while the integration was reloading
                if not self.config["levels"][level] or not details["active"]:
                    # Off: nothing is remembered, so turning it on announces what is open then.
                    self._announced[level], self._dismissed[level] = set(), set()
                    dismiss(self.hass, level)
                    continue
                self._announced[level] = details["active"]
                self._dismissed[level] &= details["active"]
                if details["new"] and not self._quiet:
                    title, message = texts(level, details, lang, panel=self._panel)
                    _show(self.hass, level, title, message)
                    messages.append((level, title, message))
                elif self._dismissed[level] == details["active"]:
                    # Only problems the user has closed before are left.
                    if level in self.hass.data.get(SHOWN, {}):
                        dismiss(self.hass, level)
                elif level not in self.hass.data.get(SHOWN, {}) or set(details["active"]) != set(before[level]):
                    # Back after a restart, or some problems are solved and none is new.
                    _show(self.hass, level, *open_texts(level, details, lang, panel=self._panel))
            self._quiet = False
            still_open = [open_texts(level, results[level], lang, panel=self._panel)
                          for level in LEVELS if self._announced[level]]
            sent = self.hass.data.setdefault(SUMMARY_SENT, {})
            self._summary = {item for item in self._summary if still_open and sent.get(item) != "delivered"}
            saved = await self._save()
            # Everything open in one message, also what is new.
            summary_to = [item for item in sorted(self._summary) if saved and item not in sent
                          and self.hass.services.has_service("notify", item)]
            if summary_to:
                sent.update(dict.fromkeys(summary_to, "sending"))
                self.hass.async_create_background_task(
                    self._async_send_summary(still_open[0][0], "\n\n".join(text for _, text in still_open), summary_to),
                    f"{DOMAIN}_notify_open")
            others = [item for item in self.config["notify_services"] if item not in summary_to]
            for level, title, message in messages if others else []:
                self.hass.async_create_background_task(
                    async_send(self.hass, title, message, others), f"{DOMAIN}_notify_{level}")
            return [level for level, _, _ in messages]

    async def _async_send_summary(self, title: str, message: str, services: list[str]) -> None:
        """A service that did not take the message gets it after the next audit."""
        sent = self.hass.data[SUMMARY_SENT]
        delivered: list[str] = []
        try:
            delivered = (await async_send(self.hass, title, message, services))["delivered"]
        finally:
            for service in services:
                if f"notify.{service}" in delivered:
                    sent[service] = "delivered"
                    self._summary.discard(service)
                else:
                    sent.pop(service, None)
        await self._save()
