# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

from homeassistant.components.binary_sensor import BinarySensorEntity

from .const import DOMAIN
from .entity import GroupAlarmOrgEntity
from .reachability import GroupAlarmReachableBinarySensor


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities(
        [
            *(GroupAlarmActiveBinarySensor(coordinator, org_id) for org_id in coordinator.orgs),
            GroupAlarmReachableBinarySensor(coordinator),
        ]
    )


class GroupAlarmActiveBinarySensor(GroupAlarmOrgEntity, BinarySensorEntity):
    """On while the latest alarm of the organization is running."""

    _attr_translation_key = "active"

    def __init__(self, coordinator, org_id):
        super().__init__(coordinator, org_id, "active")

    @property
    def is_on(self):
        # Use the alarm list, which is fetched on every poll. The alarm details
        # are cached and may lag behind when an alarm is closed.
        return self.coordinator.is_org_alarm_active(self.org_id)
