# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

"""Diagnostics download (Settings > Devices & services > GroupAlarm > ⋮)."""

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_API_TOKEN, DOMAIN
from .utils import is_alarm_active

TO_REDACT = {CONF_API_TOKEN}


def _alarm_summary(alarm: dict | None) -> dict | None:
    # Only metadata: no alarm text and no data of other members.
    if not alarm:
        return None

    return {
        "id": alarm.get("id"),
        "organizationID": alarm.get("organizationID"),
        "keyword": (alarm.get("event") or {}).get("name"),
        "startDate": alarm.get("startDate"),
        "endDate": alarm.get("endDate"),
        "active": is_alarm_active(alarm),
        "feedback_entries": len(alarm.get("feedback") or []),
        "selfFeedback": alarm.get("selfFeedback"),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data or {}

    organizations = {}

    for org_id, org_data in (data.get("organizations") or {}).items():
        alarms = org_data.get("alarms") or []
        organizations[org_id] = {
            "name": coordinator.org_info.get(org_id, {}).get("name"),
            "alarms_in_list": len(alarms),
            "latest_in_list": _alarm_summary(alarms[0] if alarms else None),
            "latest_details": _alarm_summary(org_data.get("latest_alarm")),
        }

    return {
        "entry": {
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": str(coordinator.update_interval),
            "user_id_known": coordinator.user_id is not None,
            "device_id_known": coordinator.device_id is not None,
            "last_slow_refresh": (
                coordinator._last_slow_refresh.isoformat()
                if coordinator._last_slow_refresh
                else None
            ),
            "appointments": {
                org_id: len(items)
                for org_id, items in (data.get("appointments") or {}).items()
            },
            "alarm_list_path": coordinator.list_stats,
            "alarmed_path": coordinator.alarmed_stats,
        },
        "organizations": organizations,
    }
