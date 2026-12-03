"""Common entity lifecycle for aggregate audit state."""

from homeassistant.helpers.entity import Entity


class AuditEntity(Entity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, entry, key, name):
        self._audit_state = entry.runtime_data.audit_state
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_name = name

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self._audit_state.subscribe(self.async_write_ha_state))
