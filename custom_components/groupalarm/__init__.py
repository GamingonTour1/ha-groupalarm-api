# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import GroupAlarmAPI
from .const import (
    CONF_ALARMED_SCAN_INTERVAL,
    CONF_API_TOKEN,
    CONF_APPOINTMENT_LOOKAHEAD_DAYS,
    CONF_ENABLE_APPOINTMENTS,
    CONF_HUB_NAME,
    CONF_ORGANIZATIONS,
    CONF_SCAN_INTERVAL,
    DEFAULT_ALARMED_SCAN_INTERVAL,
    DEFAULT_APPOINTMENT_LOOKAHEAD_DAYS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .coordinator import GroupAlarmCoordinator
from .services import async_setup_services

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
        config_entry=entry,
    )

    await coordinator.async_config_entry_first_refresh()

    _async_set_account_unique_id(hass, entry, coordinator.user_id)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    entry.async_on_unload(entry.add_update_listener(update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    coordinator.async_start_alarmed_polling()
    entry.async_on_unload(coordinator.async_stop_alarmed_polling)

    _async_remove_stale_devices(hass, entry, coordinator.orgs)

    return True


def _async_set_account_unique_id(hass: HomeAssistant, entry: ConfigEntry, user_id):
    """Entries created before 2.7.1 have no unique ID: use the account ID."""

    if entry.unique_id or not user_id:
        return

    unique_id = str(user_id)

    if any(
        other.unique_id == unique_id
        for other in hass.config_entries.async_entries(DOMAIN)
    ):
        # Two old entries of the same account keep working side by side.
        return

    hass.config_entries.async_update_entry(entry, unique_id=unique_id)


def _async_remove_stale_devices(hass: HomeAssistant, entry: ConfigEntry, orgs):
    """Remove devices of organizations that are no longer selected.

    Devices of selected organizations are kept, so that their entities keep
    area, labels and other settings across reloads and updates.
    """

    dev_reg = dr.async_get(hass)
    wanted = {(DOMAIN, f"org_{int(org_id)}") for org_id in orgs}
    wanted.add((DOMAIN, f"hub_{entry.entry_id}"))

    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if not device.identifiers & wanted:
            dev_reg.async_remove_device(device.id)


# Suffixes of the unique IDs, which used to start with the organization name
# (e.g. "umweltschutzeinheit_latest_alarm") and now start with its ID
# ("org_13955_latest_alarm"), so that renaming an organization in GroupAlarm
# does not create new entities.
_UNIQUE_ID_SUFFIXES = ("_latest_alarm", "_alarm_accept", "_alarm_decline", "_active")


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old config entries."""

    if entry.version > 1:
        # Downgrade from a future version.
        return False

    if entry.minor_version < 2:
        await _async_migrate_unique_ids(hass, entry)
        hass.config_entries.async_update_entry(entry, minor_version=2)

    return True


async def _async_migrate_unique_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unique IDs per organization ID instead of organization name (1.1 -> 1.2).

    Entity IDs, names, areas and labels are kept: only the unique ID changes.
    """

    dev_reg = dr.async_get(hass)

    def org_id_of(device_id):
        device = dev_reg.async_get(device_id) if device_id else None
        for domain, identifier in device.identifiers if device else ():
            if domain == DOMAIN and identifier.startswith("org_"):
                return identifier[4:]
        return None

    @callback
    def update_unique_id(entity: er.RegistryEntry):
        if entity.unique_id.startswith("org_"):
            return None

        if entity.domain == "calendar":
            new_id = f"{entry.entry_id}_calendar"
            return None if entity.unique_id == new_id else {"new_unique_id": new_id}

        org_id = org_id_of(entity.device_id)

        if org_id is None:
            return None

        for suffix in _UNIQUE_ID_SUFFIXES:
            if entity.unique_id.endswith(suffix):
                return {"new_unique_id": f"org_{org_id}{suffix}"}

        return None

    await er.async_migrate_entries(hass, entry.entry_id, update_unique_id)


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
