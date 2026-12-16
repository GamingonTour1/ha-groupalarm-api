# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

"""Base entity for the entities of one GroupAlarm organization."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class GroupAlarmOrgEntity(CoordinatorEntity):
    """Entity that belongs to the device of one organization.

    The entity name comes from the translations (translation_key) and is
    shown after the organization name, e.g. "Feuerwehr Rodenberg Latest alarm".
    Unique IDs are based on the organization ID, so renaming an organization
    in GroupAlarm does not create new entities.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator, org_id, key: str):
        super().__init__(coordinator)

        self.org_id = int(org_id)

        org = coordinator.org_info.get(self.org_id, {})
        org_name = org.get("name", f"Org {self.org_id}")

        self._attr_unique_id = f"org_{self.org_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"org_{self.org_id}")},
            name=org_name,
            manufacturer="GroupAlarm",
            model="Organization",
        )
