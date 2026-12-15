# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .utils import slugify


async def async_setup_entry(
    hass,
    entry,
    async_add_entities,
):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    for org_id in coordinator.orgs:
        entities.append(GroupAlarmFeedbackButton(coordinator, org_id, True))
        entities.append(GroupAlarmFeedbackButton(coordinator, org_id, False))

    async_add_entities(entities)


class GroupAlarmFeedbackButton(CoordinatorEntity, ButtonEntity):
    """Accept or decline the latest alarm of an organization."""

    def __init__(self, coordinator, org_id, response: bool):
        super().__init__(coordinator)

        self.org_id = int(org_id)
        self.response = response

        org = coordinator.org_info.get(self.org_id, {})
        org_name = org.get("name", f"Org {self.org_id}")
        org_slug = slugify(org_name)

        suffix = "accept" if response else "decline"

        self._attr_name = f"{org_name} {'Accept' if response else 'Decline'} Alarm"
        self._attr_unique_id = f"{org_slug}_alarm_{suffix}"
        self._attr_icon = "mdi:check-circle" if response else "mdi:close-circle"

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"org_{self.org_id}")},
            name=org_name,
            manufacturer="GroupAlarm",
            model="Organization",
        )

    @property
    def available(self) -> bool:
        # Only offer feedback while the latest alarm is still running and
        # still waits for our answer (GroupAlarm does not allow changing it).
        if not super().available or not self.coordinator.is_org_alarm_active(
            self.org_id
        ):
            return False

        org_data = self.coordinator.data["organizations"].get(self.org_id) or {}
        latest = org_data.get("latest_alarm") or {}

        return (latest.get("selfFeedback") or {}).get("state") == "WAITING"

    async def async_press(self) -> None:
        alarm_id = self.coordinator.get_latest_alarm_id(self.org_id)

        if not alarm_id:
            raise HomeAssistantError("No GroupAlarm alarm to answer")

        result = await self.coordinator.async_send_alarm_feedback(
            alarm_id=alarm_id,
            response=self.response,
        )

        if not result["success"]:
            raise HomeAssistantError(
                f"GroupAlarm feedback failed: {result['message']}"
            )
