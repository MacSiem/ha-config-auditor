"""An administrator can request the same server audit as the panel."""

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError
from .audit import async_run_audit
from .entity import AuditEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([AuditButton(entry)])


class AuditButton(AuditEntity, ButtonEntity):
    _platform_domain = "button"
    def __init__(self, entry):
        super().__init__(entry, "run_audit", "Run audit")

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
        report = await async_run_audit(self.hass)
        if not await authorized():
            raise HomeAssistantError("Audit authorization is no longer valid")
        self._audit_state.publish(report)
