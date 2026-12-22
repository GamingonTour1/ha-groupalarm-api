# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

from homeassistant.components.sensor import SensorEntity

from .const import DOMAIN
from .coordinator import alarm_groups
from .entity import GroupAlarmOrgEntity
from .reachability import GroupAlarmLastSuccessSensor
from .utils import find_what3words, what3words_url


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities(
        [
            *(GroupAlarmLatestSensor(coordinator, org_id) for org_id in coordinator.orgs),
            GroupAlarmLastSuccessSensor(coordinator),
        ]
    )


def _feedback_summary(feedback) -> dict:
    """Count positive, negative and open answers of all alarmed members."""

    summary = {"positive": 0, "negative": 0, "waiting": 0}

    if not isinstance(feedback, list):
        return summary

    for entry in feedback:
        if entry.get("state") == "RESPONDED":
            summary["positive" if entry.get("feedback") else "negative"] += 1
        elif entry.get("state") == "WAITING":
            summary["waiting"] += 1

    return summary


class GroupAlarmLatestSensor(GroupAlarmOrgEntity, SensorEntity):
    """ID of the latest alarm of the organization, details as attributes."""

    _attr_translation_key = "latest_alarm"

    # feedback (one entry per alarmed member) and alarmResources (full label
    # and organization tree) easily exceed the recorder's 16 KB limit, which
    # makes Home Assistant drop *all* attributes from the history. Keep them
    # in the live state for automations, but do not record them.
    _unrecorded_attributes = frozenset({"feedback", "alarmResources"})

    def __init__(self, coordinator, org_id):
        super().__init__(coordinator, org_id, "latest_alarm")

    @property
    def native_value(self):
        org_data = self.coordinator.data["organizations"].get(self.org_id)

        if not org_data:
            return "no_alarm"

        alarms = org_data.get("alarms", [])

        if not alarms:
            return "no_alarm"

        return alarms[0].get("id")

    @property
    def extra_state_attributes(self):

        org_data = self.coordinator.data["organizations"].get(self.org_id)

        if not org_data:
            return {}

        alarms = org_data.get("alarms", [])
        latest = org_data.get("latest_alarm") or {}

        if not alarms:
            return {}

        optional = latest.get("optionalContent")
        optional = optional if isinstance(optional, dict) else {}
        event = latest.get("event")
        event = event if isinstance(event, dict) else {}

        return {
            "keyword": event.get("name"),
            "address": optional.get("address"),
            "latitude": optional.get("latitude"),
            "longitude": optional.get("longitude"),
            "message": latest.get("message"),
            "what3words": find_what3words(latest.get("message")),
            "what3wordsUrl": what3words_url(find_what3words(latest.get("message"))),
            "event": latest.get("event"),
            "creator": alarms[0].get("creatorName"),
            "startDate": alarms[0].get("startDate"),
            "endDate": alarms[0].get("endDate"),
            "alarmResources": latest.get("alarmResources"),
            "alarmGroups": alarm_groups(latest.get("alarmResources")),
            "optionalContent": latest.get("optionalContent"),
            "feedback": latest.get("feedback"),
            "feedbackSummary": _feedback_summary(latest.get("feedback")),
            "selfFeedback": latest.get("selfFeedback"),
        }
