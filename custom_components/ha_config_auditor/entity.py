"""Common entity lifecycle for aggregate audit state."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, VERSION


# Entity IDs stay the same in every language, so automations and dashboards
# written from the README work everywhere. Names are still translated.
OBJECT_IDS = {"fail": "errors", "warning": "warnings", "skipped": "not_checked"}


class AuditEntity(Entity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _platform_domain = ""

    def __init__(self, entry, key, name):
        self._audit_state = entry.runtime_data.audit_state
        self.entity_id = f"{self._platform_domain}.config_auditor_{OBJECT_IDS.get(key, key)}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Config Auditor",
            manufacturer="HA Tools",
            model="Config Auditor",
            sw_version=VERSION,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self._audit_state.subscribe(self.async_write_ha_state))
