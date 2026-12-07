"""Repairs: optional issues for findings, and the card resource switch."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from . import frontend
from .audit import STATUS_FAIL, STATUS_WARNING
from .const import DOMAIN, ISSUE_LEGACY_RESOURCE, REPAIR_ISSUE_PREFIX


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
            translation_key="finding",
            translation_placeholders={
                "title": finding["title"],
                "detail": finding["detail"],
                "fix": finding.get("fix") or "-",
            },
        )
    for issue_id in _issue_ids(hass) - wanted:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
    return len(wanted)


def async_clear_issues(hass: HomeAssistant) -> None:
    """Remove every issue this integration created."""
    for issue_id in _issue_ids(hass):
        ir.async_delete_issue(hass, DOMAIN, issue_id)


class LegacyCardResourceFlow(RepairsFlow):
    """Switch the old resource in place once the administrator confirms.

    The resource keeps its ID and only its URL changes, so dashboard cards keep
    loading. Afterwards removing the Dashboard entry in HACS deletes only its
    own files.
    """

    async def async_step_init(self, user_input=None):
        # Home Assistant passes the issue data to the first step; the change
        # happens only after the administrator submits the confirm step.
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            result = await frontend.async_switch_legacy_resource(self.hass)
            if result == "migration_required":
                errors["base"] = "legacy_resource_remains"
            elif result == "manual_required":
                errors["base"] = "resources_unavailable"
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_LEGACY_RESOURCE)
                return self.async_create_entry(title="", data={})
        urls = frontend.legacy_resource_urls(self.hass)
        return self.async_show_form(
            step_id="confirm", data_schema=vol.Schema({}), errors=errors,
            description_placeholders={"resources": ", ".join(urls) or "—"},
        )


async def async_create_fix_flow(hass, issue_id, data):
    """Create the repair flow; HA restricts Repairs to administrators.

    Only the resource issue is fixable; findings are informational.
    """
    return LegacyCardResourceFlow()
