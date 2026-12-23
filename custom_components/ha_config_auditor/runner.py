"""What happens after every completed audit, whoever started it (6.2.6).

The start-up and 12-hour audit, the panel, the Run audit button and the
``run_audit`` action all end here: Repairs (when enabled), the audit entities,
the cached report for the card, problem notifications and the repair that
reports a repeatedly failing audit.
"""

from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Any

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

ISSUE_AUDIT_FAILED = "audit_failed"
# Start-up plus two 12-hour runs: about a day of failures before the user is asked to act.
FAILURES_BEFORE_REPAIR = 3
COUNTED = ("fail", "warning", "skipped", "pass", "info")


def summary(report: dict[str, Any], finished_at: str | None = None) -> dict[str, Any]:
    """Counts per status and the times of one audit (no titles, paths or values)."""
    counts = {status: 0 for status in COUNTED}
    for finding in report.get("findings", []):
        status = finding.get("status") if isinstance(finding, dict) else None
        if status in counts:
            counts[status] += 1
    return {
        "counts": counts,
        "generated_at": report.get("generated_at"),
        "finished_at": finished_at or datetime.now(UTC).isoformat(),
    }


async def async_finish_audit(hass, entry, runtime, report: dict[str, Any], instance: str | None) -> dict[str, Any]:
    """Publish one completed audit everywhere. ``instance`` is set when the source was confirmed."""
    options = getattr(entry, "options", {}) or {}
    if instance and options.get("create_repairs", False):
        from .repairs import async_sync_issues  # noqa: PLC0415

        try:
            async_sync_issues(hass, report)
        except Exception:  # noqa: BLE001 - Repairs must not keep the entities and card on old results
            _LOGGER.exception("Config Auditor could not update Repairs")
    state = runtime.audit_state
    state.publish(report)
    if hasattr(state, "cache_report"):
        state.cache_report(report, instance)
    audit_succeeded(hass, runtime)
    result = summary(report)
    runtime.last_summary = result
    runtime.generation = getattr(runtime, "generation", 0) + 1
    notifier = getattr(runtime, "notifier", None)
    if notifier is not None:
        await notifier.async_evaluate(report)
    return result


def audit_succeeded(hass, runtime) -> None:
    # The issue is not persistent: after a restart it exists only once created again.
    if getattr(runtime, "failures", 0) >= FAILURES_BEFORE_REPAIR:
        from homeassistant.helpers import issue_registry as ir  # noqa: PLC0415

        ir.async_delete_issue(hass, DOMAIN, ISSUE_AUDIT_FAILED)
    runtime.failures = 0


def audit_failed(hass, runtime, err: BaseException) -> None:
    """Count a failed audit; after a few in a row ask the user to act in Repairs."""
    from homeassistant.helpers import issue_registry as ir  # noqa: PLC0415

    runtime.failures = getattr(runtime, "failures", 0) + 1
    if runtime.failures < FAILURES_BEFORE_REPAIR:
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_AUDIT_FAILED,
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_AUDIT_FAILED,
        translation_placeholders={"count": str(runtime.failures), "error": type(err).__name__},
    )
