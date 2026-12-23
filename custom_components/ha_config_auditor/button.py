"""An administrator can request the same server audit as the panel."""

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError
from .audit import async_run_audit
from .const import DOMAIN
from .entity import AuditEntity
from .report_identity import async_report_source
from .runner import async_finish_audit, audit_failed


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([AuditButton(entry)])


class AuditButton(AuditEntity, ButtonEntity):
    _platform_domain = "button"
    def __init__(self, entry):
        super().__init__(entry, "run_audit", "Run audit")
        self._entry = entry

    @property
    def available(self):
        return self._audit_state.active

    async def async_press(self):
        user_id = self._context.user_id if self._context else None

        async def authorized():
            if not self._audit_state.active:
                return False
            if user_id is None:
                # Automations and scripts started by HA itself carry no user;
                # only administrators can create them.
                return True
            user = await self.hass.auth.async_get_user(user_id)
            return bool(user and user.is_admin and user.is_active)

        if not await authorized():
            raise HomeAssistantError("Administrator permissions are required")
        # Kept here: Home Assistant drops entry.runtime_data when the entry is unloaded.
        runtime = self._entry.runtime_data
        async with self._audit_state.lock:
            if not await authorized():
                raise HomeAssistantError("Audit authorization is no longer valid")
            try:
                before = await async_report_source(self.hass, user_id)
                report = await async_run_audit(self.hass)
                after = await async_report_source(self.hass, user_id)
            except Exception as err:
                if not self._audit_state.active:
                    raise HomeAssistantError(
                        "Config Auditor is not loaded", translation_domain=DOMAIN, translation_key="not_loaded") from err
                audit_failed(self.hass, runtime, err)
                raise HomeAssistantError(
                    "The audit could not run", translation_domain=DOMAIN, translation_key="audit_failed") from err
            if not await authorized():
                raise HomeAssistantError("Audit authorization is no longer valid")
            same_instance = before.get("instance") and before.get("instance") == after.get("instance")
            await async_finish_audit(self.hass, self._entry, runtime, report,
                                     after.get("instance") if same_instance else None)
