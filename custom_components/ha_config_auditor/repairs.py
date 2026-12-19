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


def async_sync_issues(hass: HomeAssistant, report: dict[str, Any]) -> int:
    """Mirror fail/warning findings as Repairs issues; clear resolved ones."""
    wanted: set[str] = set()
    for finding in report.get("findings", []):
        if finding["status"] not in (STATUS_FAIL, STATUS_WARNING):
            continue
        issue_id = f"{REPAIR_ISSUE_PREFIX}{finding['id']}"
        wanted.add(issue_id)
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.ERROR if finding["status"] == STATUS_FAIL else ir.IssueSeverity.WARNING,
            # Cause in the check's words, then what to do; a check without a
            # suggested fix points to the panel instead of showing "-".
            translation_key="finding" if finding.get("fix") else "finding_no_fix",
            translation_placeholders={
                "title": finding["title"],
                "detail": finding["detail"],
                **({"fix": finding["fix"]} if finding.get("fix") else {}),
            },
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
    issue that is still listed as fixable, such as one left by an earlier
    version; confirming it just closes it.
    """
    return ConfirmRepairFlow()
