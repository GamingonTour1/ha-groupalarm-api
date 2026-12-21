# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

import logging
from datetime import UTC, datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    if not coordinator.enable_appointments:
        return

    async_add_entities([GroupAlarmCalendar(coordinator, entry)])


def _to_event(appointment: dict) -> CalendarEvent:
    return CalendarEvent(
        summary=appointment.get("display_name", appointment.get("name", "")),
        start=datetime.fromisoformat(appointment["startDate"]),
        end=datetime.fromisoformat(appointment["endDate"]),
        description=appointment.get("description", ""),
        location=appointment.get("location", ""),
    )


class GroupAlarmCalendar(CoordinatorEntity, CalendarEntity):
    """Appointments of the selected organizations the user takes part in."""

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)

        self._attr_name = f"GroupAlarm {coordinator.hub_name}"
        self._attr_unique_id = f"{entry.entry_id}_calendar"

    def _appointments(self) -> list[dict]:
        appointments = []

        for org_events in self.coordinator.data.get("appointments", {}).values():
            appointments.extend(org_events)

        return appointments

    @property
    def event(self):
        appointments = sorted(
            self._appointments(), key=lambda x: x.get("startDate", "")
        )

        now = datetime.now(UTC)

        for appointment in appointments:
            try:
                event = _to_event(appointment)
            except (KeyError, TypeError, ValueError):
                continue

            # Appointments are refreshed every few minutes only: skip those
            # that ended in the meantime.
            if event.end.tzinfo is not None and event.end <= now:
                continue

            return event

        return None

    async def async_get_events(self, hass, start_date, end_date):
        events = []

        for appointment in self._appointments():
            try:
                event = _to_event(appointment)
            except (KeyError, TypeError, ValueError) as err:
                _LOGGER.debug("Skipping invalid appointment: %s", err)
                continue

            if event.end < start_date or event.start > end_date:
                continue

            events.append(event)

        return events
