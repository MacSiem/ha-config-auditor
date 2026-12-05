"""Aggregate problem state; incomplete audits cannot prove absence of problems."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from .entity import AuditEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([AuditProblem(entry)])


class AuditProblem(AuditEntity, BinarySensorEntity):
    _platform_domain = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, entry):
        super().__init__(entry, "problem", "Problem")

    @property
    def available(self):
        return self._audit_state.active and self._audit_state.snapshot is not None

    @property
    def is_on(self):
        snapshot = self._audit_state.snapshot
        if snapshot is None:
            return None
        if snapshot["fail"] or snapshot["warning"]:
            return True
        return None if snapshot["skipped"] else False
