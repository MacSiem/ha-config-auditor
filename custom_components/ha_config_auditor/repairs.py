"""Repairs: optional issues for findings."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import ConfirmRepairFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .audit import STATUS_FAIL, STATUS_WARNING
from .const import DOMAIN, REPAIR_ISSUE_PREFIX


def _issue_ids(hass: HomeAssistant) -> set[str]:
    registry = ir.async_get(hass)
    return {
        issue_id
        for (domain, issue_id) in registry.issues
        if domain == DOMAIN and issue_id.startswith(REPAIR_ISSUE_PREFIX)
    }


# Repairs are readable by every Home Assistant user (the core command
# repairs/list_issues needs no administrator), so an issue carries only a
# general text chosen by the check ID: no user names, file paths, keys or
# addresses. The details stay in the administrator-only Config Auditor panel.
# A count is allowed. Placeholders for the legacy keys of 6.2.5 and earlier
# ("finding", "finding_no_fix") are replaced on the next audit.
KNOWN_FINDINGS = frozenset({
    "auth_legacy_api_password", "auth_trusted_networks", "auth_admin_mfa",
    "http_transport", "http_trusted_proxies", "http_ip_ban", "yaml_plaintext_secrets",
})
GENERIC_KEY = "finding_generic"
LEGACY_KEYS = frozenset({"finding", "finding_no_fix"})


def _count(finding: dict[str, Any]) -> str | None:
    """Number of items behind a finding, taken from its evidence (never the items)."""
    evidence = finding.get("evidence") if isinstance(finding.get("evidence"), dict) else {}
    if finding.get("id") == "auth_admin_mfa":
        value = evidence.get("without_mfa")
        return str(len(value)) if isinstance(value, list) else None
    if finding.get("id") == "yaml_plaintext_secrets":
        value = evidence.get("total")
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else None
    return None


def issue_text(finding: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """Translation key and placeholders for a finding; never any detail text."""
    finding_id = finding.get("id")
    if finding_id not in KNOWN_FINDINGS:
        return GENERIC_KEY, {}
    count = _count(finding)
    return f"finding_{finding_id}", ({"count": count} if count is not None else {})


def _drop_legacy_issues(hass: HomeAssistant) -> None:
    """Delete issues of 6.2.5 and earlier: they still carry names, paths and keys."""
    registry = ir.async_get(hass)
    for (domain, issue_id), issue in list(registry.issues.items()):
        if (domain == DOMAIN and issue_id.startswith(REPAIR_ISSUE_PREFIX)
                and getattr(issue, "translation_key", None) in LEGACY_KEYS):
            ir.async_delete_issue(hass, DOMAIN, issue_id)


def async_sync_issues(hass: HomeAssistant, report: dict[str, Any]) -> int:
    """Mirror fail/warning findings as Repairs issues; clear resolved ones."""
    _drop_legacy_issues(hass)
    wanted: set[str] = set()
    for finding in report.get("findings", []):
        if finding["status"] not in (STATUS_FAIL, STATUS_WARNING):
            continue
        issue_id = f"{REPAIR_ISSUE_PREFIX}{finding['id']}"
        wanted.add(issue_id)
        key, placeholders = issue_text(finding)
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.ERROR if finding["status"] == STATUS_FAIL else ir.IssueSeverity.WARNING,
            translation_key=key,
            translation_placeholders=placeholders or None,
        )
    # An incomplete check cannot prove that missing findings were resolved.
    # Explicit pass/info results still resolve their own previous issue.
    findings = report.get("findings", [])
    complete = all(f.get("status") != "skipped"
                   and f.get("evidence", {}).get("complete", True) is not False
                   for f in findings)
    resolved = {f"{REPAIR_ISSUE_PREFIX}{f['id']}" for f in findings
                if f.get("status") in ("pass", "info")
                and f.get("evidence", {}).get("complete", True) is not False}
    for issue_id in _issue_ids(hass) - wanted:
        if complete or issue_id in resolved:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
    return len(wanted)


def async_clear_issues(hass: HomeAssistant) -> None:
    """Remove every issue this integration created."""
    for issue_id in _issue_ids(hass):
        ir.async_delete_issue(hass, DOMAIN, issue_id)


async def async_create_fix_flow(hass, issue_id, data):
    """Create a repair flow; HA restricts Repairs to administrators.

    Findings are informational (not fixable). A flow is created only for an
    issue listed as fixable: the unreadable recovery copy, or one left by an
    earlier version; confirming it just closes it.
    """
    return ConfirmRepairFlow()
