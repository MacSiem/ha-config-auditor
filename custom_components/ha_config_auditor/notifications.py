"""Problem notifications out of the box (6.2.6).

After every audit (at start-up, every 12 hours, from the panel, the Run audit
button or the ``run_audit`` action) Config Auditor compares the failed checks
with the ones it already announced. When a new error appears it creates one
Home Assistant notification (fixed ID, so there is never more than one) and,
optionally, sends the same text to notify services chosen in the options. The
notification disappears by itself when an audit shows no errors any more.

The announced checks are kept in a small Store, so a restart does not announce
the same ongoing problem again. When some problems are solved and none is new,
the notification still shown is rewritten quietly with the problems that remain
(also the one shown before a reload); phones get nothing. A check that could not run (or an incomplete
check) proves nothing: it neither announces nor resolves anything.
Warnings work the same way but are off by default.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.helpers.storage import Store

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

TEXT = {
    "en": {
        "fail": (
            "Config Auditor: {new} new configuration {new_errors}",
            "The audit found {new} new {new_errors}; {total} {total_errors} in total now.\n\n{items}\n\n"
            "What to do: open Config Auditor in the sidebar (administrators) to see the cause and the "
            "suggested fix for each check. This notification disappears by itself after an audit finds "
            "no errors."),
        "warning": (
            "Config Auditor: {new} new {new_warnings}",
            "The audit found {new} new {new_warnings}; {total} {total_warnings} in total now.\n\n{items}\n\n"
            "What to do: open Config Auditor in the sidebar (administrators) to see the details. This "
            "notification disappears by itself after an audit finds no warnings."),
        "fail_open": (
            "Config Auditor: {total} configuration {total_errors}",
            "{total} configuration {total_errors} {remain}; the others reported earlier are solved.\n\n{items}\n\n"
            "What to do: open Config Auditor in the sidebar (administrators) to see the cause and the "
            "suggested fix for each check. This notification disappears by itself after an audit finds "
            "no errors."),
        "warning_open": (
            "Config Auditor: {total} {total_warnings}",
            "{total} {total_warnings} {remain}; the others reported earlier are solved.\n\n{items}\n\n"
            "What to do: open Config Auditor in the sidebar (administrators) to see the details. This "
            "notification disappears by itself after an audit finds no warnings."),
        "test": (
            "Config Auditor: test notification",
            "Notifications work. This is where Config Auditor reports new configuration errors found by an audit."),
        "more": "… and {count} more",
    },
    "pl": {
        "fail": (
            "Config Auditor: nowe błędy konfiguracji ({new})",
            "Audyt znalazł nowe błędy: {new}; razem błędów teraz: {total}.\n\n{items}\n\n"
            "Co zrobić: otwórz Config Auditor w pasku bocznym (administratorzy), aby zobaczyć przyczynę "
            "i proponowaną poprawkę dla każdego sprawdzenia. To powiadomienie zniknie samo, gdy audyt "
            "nie znajdzie żadnego błędu."),
        "warning": (
            "Config Auditor: nowe ostrzeżenia ({new})",
            "Audyt znalazł nowe ostrzeżenia: {new}; razem ostrzeżeń teraz: {total}.\n\n{items}\n\n"
            "Co zrobić: otwórz Config Auditor w pasku bocznym (administratorzy), aby zobaczyć szczegóły. "
            "To powiadomienie zniknie samo, gdy audyt nie znajdzie żadnego ostrzeżenia."),
        "fail_open": (
            "Config Auditor: błędy konfiguracji ({total})",
            "Zostały błędy konfiguracji: {total}; pozostałe zgłoszone wcześniej są rozwiązane.\n\n{items}\n\n"
            "Co zrobić: otwórz Config Auditor w pasku bocznym (administratorzy), aby zobaczyć przyczynę "
            "i proponowaną poprawkę dla każdego sprawdzenia. To powiadomienie zniknie samo, gdy audyt "
            "nie znajdzie żadnego błędu."),
        "warning_open": (
            "Config Auditor: ostrzeżenia ({total})",
            "Zostały ostrzeżenia: {total}; pozostałe zgłoszone wcześniej są rozwiązane.\n\n{items}\n\n"
            "Co zrobić: otwórz Config Auditor w pasku bocznym (administratorzy), aby zobaczyć szczegóły. "
            "To powiadomienie zniknie samo, gdy audyt nie znajdzie żadnego ostrzeżenia."),
        "test": (
            "Config Auditor: powiadomienie testowe",
            "Powiadomienia działają. Tak Config Auditor zgłosi nowe błędy konfiguracji znalezione przez audyt."),
        "more": "… i jeszcze {count}",
    },
}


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


def texts(level: str, details: dict[str, Any], lang: str) -> tuple[str, str]:
    words = TEXT[lang]
    title, message = words[level]
    new = details["new"]
    lines = [f"- {details['titles'].get(item, item)}" for item in new[:MAX_LISTED]]
    if len(new) > MAX_LISTED:
        lines.append(words["more"].format(count=len(new) - MAX_LISTED))
    values = _counted({"new": len(new), "total": details["total"], "items": "\n".join(lines)})
    return title.format(**values), message.format(**values)


def open_texts(level: str, details: dict[str, Any], lang: str) -> tuple[str, str]:
    """Title and message for the problems of a level still open (none of them new)."""
    words = TEXT[lang]
    title, message = words[f"{level}_open"]
    titles = sorted((details["titles"].get(item, item) for item in details["active"]), key=lambda text: (text.casefold(), text))
    lines = [f"- {text}" for text in titles[:MAX_LISTED]]
    if len(titles) > MAX_LISTED:
        lines.append(words["more"].format(count=len(titles) - MAX_LISTED))
    values = _counted({"total": len(titles), "items": "\n".join(lines)})
    return title.format(**values), message.format(**values)


def shown_notification(hass, notification_id: str) -> dict | None:
    """The notification as Home Assistant shows it now, or None (dismissed, or gone with a restart)."""
    from homeassistant.components import persistent_notification  # noqa: PLC0415

    try:
        return persistent_notification._async_get_or_create_notifications(hass).get(notification_id)
    except Exception:  # noqa: BLE001 - internal helper; without it nothing is rewritten
        return None


def rewrite_quietly(hass, notification_id: str, title: str, message: str) -> bool:
    """Fewer problems are not news: update the shown notification, never phones.

    A notification that is not shown (dismissed, or gone with a restart of
    Home Assistant) is not shown again. The text is written only when it differs.
    """
    from homeassistant.components import persistent_notification  # noqa: PLC0415

    shown = shown_notification(hass, notification_id)
    if shown is None or (shown.get("title"), shown.get("message")) == (title, message):
        return False
    persistent_notification.async_create(hass, message, title=title, notification_id=notification_id)
    return True


def _clean_memory(data: Any) -> dict[str, set[str]]:
    """Stored memory: {"version": 1, "announced": {"fail": [ids], "warning": [ids]}}."""
    announced: dict[str, set[str]] = {level: set() for level in LEVELS}
    if isinstance(data, dict) and data.get("version") == STORE_VERSION and isinstance(data.get("announced"), dict):
        for level in LEVELS:
            items = data["announced"].get(level)
            if isinstance(items, list):
                announced[level] = {item for item in items if isinstance(item, str) and item}
    return announced


async def async_deliver(hass, title: str, message: str, services: list[str], persistent_id: str) -> dict:
    """HA notification plus each chosen notify service; one failing phone never stops the others."""
    from homeassistant.components import persistent_notification  # noqa: PLC0415

    delivered, skipped = [], []
    persistent_notification.async_create(hass, message, title=title, notification_id=persistent_id)
    delivered.append("persistent_notification")
    for service in services:
        if not hass.services.has_service("notify", service):
            _LOGGER.warning("Config Auditor: notify.%s is not available; skipped", service)
            skipped.append(f"notify.{service}")
            continue
        try:
            await hass.services.async_call("notify", service, {"title": title, "message": message}, blocking=True)
            delivered.append(f"notify.{service}")
        except Exception as err:  # noqa: BLE001 - one phone must not stop the others
            _LOGGER.warning("Config Auditor: could not send to notify.%s: %s", service, err)
            skipped.append(f"notify.{service}")
    return {"delivered": delivered, "skipped": skipped}


async def async_send_test(hass, config: dict) -> dict:
    title, message = TEXT[language(hass)]["test"]
    return await async_deliver(hass, title, message, config["notify_services"], TEST_NOTIFICATION_ID)


def dismiss(hass, level: str) -> None:
    from homeassistant.components import persistent_notification  # noqa: PLC0415

    persistent_notification.async_dismiss(hass, NOTIFICATION_ID[level])


def notification_store(hass) -> Store:
    return Store(hass, STORE_VERSION, STORE_KEY, private=True, atomic_writes=True)


class ProblemNotifier:
    """Announces new problems once; one evaluation at a time."""

    def __init__(self, hass, options, store: Store | None = None) -> None:
        self.hass = hass
        self._store = store or notification_store(hass)
        self.config = notification_config(options)
        self._announced: dict[str, set[str]] = {level: set() for level in LEVELS}
        self._lock = asyncio.Lock()

    async def async_load(self) -> None:
        try:
            data = await self._store.async_load()
        except Exception:  # noqa: BLE001 - worst case one problem is announced again
            _LOGGER.warning("Config Auditor: notification memory unreadable; starting empty")
            data = None
        self._announced = _clean_memory(data)

    @property
    def announced(self) -> dict[str, list[str]]:
        return {level: sorted(items) for level, items in self._announced.items()}

    async def async_evaluate(self, report: dict) -> list[str]:
        """Announce new problems of an audit; never raises. Returns the levels sent."""
        try:
            return await self._async_evaluate(report)
        except Exception:  # noqa: BLE001 - a notification must never break the audit
            _LOGGER.exception("Config Auditor notification check failed")
            return []

    async def _async_evaluate(self, report: dict) -> list[str]:
        async with self._lock:
            results = evaluate(report, self._announced)
            before = self.announced
            to_send = []
            for level in LEVELS:
                details = results[level]
                if not self.config["levels"][level]:
                    # Off: nothing is remembered, so turning it on announces what is open then.
                    self._announced[level] = set()
                    dismiss(self.hass, level)
                    continue
                self._announced[level] = details["active"]
                if not details["active"]:
                    dismiss(self.hass, level)
                elif details["new"]:
                    to_send.append((level, details))
                elif set(details["active"]) != set(before[level]):
                    # Some problems are solved and none is new. The announced
                    # set is kept in the Store, so this also corrects the
                    # notification shown before a reload of the integration.
                    rewrite_quietly(self.hass, NOTIFICATION_ID[level], *open_texts(level, details, language(self.hass)))
            if self.announced != before:
                await self._store.async_save({"version": STORE_VERSION, "announced": self.announced})
            lang = language(self.hass)
            for level, details in to_send:
                title, message = texts(level, details, lang)
                await async_deliver(self.hass, title, message, self.config["notify_services"], NOTIFICATION_ID[level])
            return [level for level, _ in to_send]
