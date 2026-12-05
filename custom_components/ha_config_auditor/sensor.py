"""Aggregate server audit sensors."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from .entity import AuditEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([AuditSensor(entry, key, name) for key, name in (
        ("fail", "Errors"), ("warning", "Warnings"),
        ("skipped", "Not checked"), ("last_audit", "Last audit"),
    )])


class AuditSensor(AuditEntity, SensorEntity):
    _platform_domain = "sensor"
    def __init__(self, entry, key, name):
        super().__init__(entry, key, name)
        self._key = key
        if key == "last_audit":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        else:
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def available(self):
        return self._audit_state.active and self._audit_state.snapshot is not None

    @property
    def native_value(self):
        snapshot = self._audit_state.snapshot
        return snapshot[self._key] if snapshot is not None else None
