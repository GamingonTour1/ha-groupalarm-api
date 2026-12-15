# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import device_registry as dr

from .api import GroupAlarmAPI
from .coordinator import GroupAlarmCoordinator
from .services import async_setup_services
from .const import (
    DOMAIN,
    CONF_API_TOKEN,
    CONF_HUB_NAME,
    CONF_ORGANIZATIONS,
    CONF_ENABLE_APPOINTMENTS,
    CONF_SCAN_INTERVAL,
    CONF_APPOINTMENT_LOOKAHEAD_DAYS,
    CONF_ALARMED_SCAN_INTERVAL,
    DEFAULT_ALARMED_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_APPOINTMENT_LOOKAHEAD_DAYS
)

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = ["sensor", "binary_sensor", "calendar", "button"]


async def async_setup(hass: HomeAssistant, config: dict):
    hass.data.setdefault(DOMAIN, {})
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    session = async_get_clientsession(hass)

    api = GroupAlarmAPI(
        session=session,
        api_token=entry.data[CONF_API_TOKEN],
    )

    coordinator = GroupAlarmCoordinator(
        hass=hass,
        api=api,
        hub_name=entry.data[CONF_HUB_NAME],
        orgs=entry.options.get(
            CONF_ORGANIZATIONS,
            entry.data.get(CONF_ORGANIZATIONS, []),
        ),
        enable_appointments=entry.options.get(
            CONF_ENABLE_APPOINTMENTS,
            False,
        ),
        scan_interval=entry.options.get(
            CONF_SCAN_INTERVAL,
            DEFAULT_SCAN_INTERVAL,
        ),
        appointment_lookahead_days=entry.options.get(
            CONF_APPOINTMENT_LOOKAHEAD_DAYS,
            DEFAULT_APPOINTMENT_LOOKAHEAD_DAYS,
        ),
        alarmed_scan_interval=entry.options.get(
            CONF_ALARMED_SCAN_INTERVAL,
            DEFAULT_ALARMED_SCAN_INTERVAL,
        ),
    )

    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    entry.async_on_unload(entry.add_update_listener(update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    coordinator.async_start_alarmed_polling()
    entry.async_on_unload(coordinator.async_stop_alarmed_polling)

    _async_remove_stale_devices(hass, entry, coordinator.orgs)

    return True


def _async_remove_stale_devices(hass: HomeAssistant, entry: ConfigEntry, orgs):
    """Remove devices of organizations that are no longer selected.

    Devices of selected organizations are kept, so that their entities keep
    area, labels and other settings across reloads and updates.
    """

    dev_reg = dr.async_get(hass)
    wanted = {(DOMAIN, f"org_{int(org_id)}") for org_id in orgs}

    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if not device.identifiers & wanted:
            dev_reg.async_remove_device(device.id)


async def update_listener(hass: HomeAssistant, entry: ConfigEntry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry):

    unload_ok = await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )

    if unload_ok:
        # Do not remove the devices here: unloading also happens on every
        # reload, options change and update, and removing a device deletes its
        # entities together with their settings. Devices of deselected
        # organizations are cleaned up on the next setup instead.
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok