# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .entity import GroupAlarmOrgEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    for org_id in coordinator.orgs:
        entities.append(GroupAlarmFeedbackButton(coordinator, org_id, True))
        entities.append(GroupAlarmFeedbackButton(coordinator, org_id, False))

    async_add_entities(entities)


class GroupAlarmFeedbackButton(GroupAlarmOrgEntity, ButtonEntity):
    """Accept or decline the latest alarm of an organization."""

    def __init__(self, coordinator, org_id, response: bool):
        suffix = "accept" if response else "decline"
        super().__init__(coordinator, org_id, f"alarm_{suffix}")

        self.response = response
        self._attr_translation_key = f"{suffix}_alarm"
        self._attr_icon = "mdi:check-circle" if response else "mdi:close-circle"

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
