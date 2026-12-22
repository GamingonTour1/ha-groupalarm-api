# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

import voluptuous as vol
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

SERVICE_SEND_ALARM_FEEDBACK = "send_alarm_feedback"

ATTR_ENTITY_ID = "entity_id"
ATTR_ALARM_ID = "alarm_id"
ATTR_RESPONSE = "response"
ATTR_COMMENT = "comment"
ATTR_DISTANCE = "distance"
ATTR_DURATION = "duration"

SEND_ALARM_FEEDBACK_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Optional(ATTR_ENTITY_ID): cv.entity_id,
            vol.Optional(ATTR_ALARM_ID): vol.Coerce(int),
            vol.Required(ATTR_RESPONSE): cv.boolean,
            vol.Optional(ATTR_COMMENT): vol.All(cv.string, vol.Length(max=100)),
            vol.Optional(ATTR_DISTANCE): vol.All(vol.Coerce(int), vol.Range(min=0)),
            vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.Range(min=0)),
        }
    ),
    cv.has_at_least_one_key(ATTR_ENTITY_ID, ATTR_ALARM_ID),
)


def _resolve_from_entity(hass: HomeAssistant, entity_id: str):
    """Find coordinator and organization ID for one of our entities."""

    entry = er.async_get(hass).async_get(entity_id)

    if not entry or entry.platform != DOMAIN or not entry.device_id:
        raise ServiceValidationError(
            f"{entity_id} is not an entity of the GroupAlarm integration"
        )

    coordinator = hass.data.get(DOMAIN, {}).get(entry.config_entry_id)
    device = dr.async_get(hass).async_get(entry.device_id)

    org_id = None

    if device:
        for domain, identifier in device.identifiers:
            if domain == DOMAIN and identifier.startswith("org_"):
                org_id = int(identifier[4:])

    if not coordinator or org_id is None:
        raise ServiceValidationError(
            f"Could not find the GroupAlarm organization for {entity_id}"
        )

    return coordinator, org_id


async def _async_send_alarm_feedback(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:

    alarm_id = call.data.get(ATTR_ALARM_ID)
    entity_id = call.data.get(ATTR_ENTITY_ID)

    if entity_id:
        coordinator, org_id = _resolve_from_entity(hass, entity_id)

        if alarm_id is None:
            alarm_id = coordinator.get_latest_alarm_id(org_id)
    else:
        coordinators = list(hass.data.get(DOMAIN, {}).values())

        if not coordinators:
            raise ServiceValidationError("GroupAlarm is not set up")

        # With several GroupAlarm entries use the one that knows the alarm.
        coordinator = next(
            (c for c in coordinators if c.get_alarm_by_id(alarm_id)), None
        )

        if coordinator is None:
            if len(coordinators) > 1:
                raise ServiceValidationError(
                    "Alarm not found in any GroupAlarm entry; "
                    "pass an entity of the organization"
                )
            coordinator = coordinators[0]

    if not alarm_id:
        if call.return_response:
            return {
                "success": False,
                "result": "no_alarm",
                "alarm_id": None,
                "response": call.data[ATTR_RESPONSE],
                "message": "No GroupAlarm alarm to answer",
            }
        raise ServiceValidationError("No GroupAlarm alarm to answer")

    result = await coordinator.async_send_alarm_feedback(
        alarm_id=alarm_id,
        response=call.data[ATTR_RESPONSE],
        comment=call.data.get(ATTR_COMMENT),
        distance=call.data.get(ATTR_DISTANCE),
        duration=call.data.get(ATTR_DURATION),
    )

    if call.return_response:
        # Callers asking for a response get the result instead of an error,
        # so scripts can show why a feedback was not sent.
        return result

    if not result["success"]:
        raise HomeAssistantError(f"GroupAlarm feedback failed: {result['message']}")

    return None


def async_setup_services(hass: HomeAssistant):

    async def handle_send_alarm_feedback(call: ServiceCall) -> ServiceResponse:
        return await _async_send_alarm_feedback(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_ALARM_FEEDBACK,
        handle_send_alarm_feedback,
        schema=SEND_ALARM_FEEDBACK_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
