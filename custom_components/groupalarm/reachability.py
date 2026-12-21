# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

"""Entities that show whether the GroupAlarm API is answering."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class _HubEntity(CoordinatorEntity):
    """Entity of the account (hub), not of one organization.

    It stays available while the API is down, because that is what it reports.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator, key: str):
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"hub_{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"hub_{entry_id}")},
            name=coordinator.hub_name,
            manufacturer="GroupAlarm",
            model="Account",
        )

    @property
    def available(self) -> bool:
        return True


class GroupAlarmReachableBinarySensor(_HubEntity, BinarySensorEntity):
    """On while the last poll of the GroupAlarm API succeeded."""

    _attr_translation_key = "api_reachable"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator):
        super().__init__(coordinator, "api_reachable")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.last_update_success)

    @property
    def extra_state_attributes(self):
        return {"last_error": self.coordinator.last_error}


class GroupAlarmLastSuccessSensor(_HubEntity, SensorEntity):
    """Time of the last successful poll."""

    _attr_translation_key = "last_success"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator):
        super().__init__(coordinator, "last_success")

    @property
    def native_value(self):
        return self.coordinator.last_success
