# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import GroupAlarmAPI, GroupAlarmAuthError
from .const import (
    CONF_API_TOKEN,
    CONF_ENABLE_APPOINTMENTS,
    CONF_HUB_NAME,
    CONF_ORGANIZATIONS,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# Do not show the API token in clear text.
TEXT_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class GroupAlarmConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    # 1.2: unique IDs per organization ID (see async_migrate_entry).
    MINOR_VERSION = 2

    async def async_step_user(self, user_input=None):
        errors = {}

        if user_input is not None:
            self._api_token = user_input[CONF_API_TOKEN].strip()
            self._hub_name = user_input[CONF_HUB_NAME].strip()
            self._enable_appointments = user_input.get(CONF_ENABLE_APPOINTMENTS, False)

            session = async_get_clientsession(self.hass)

            api = GroupAlarmAPI(session=session, api_token=self._api_token)

            try:
                self._organizations = await api.get_organizations()
                user = await api.get_user()
                user_id = str(user["id"])

            except GroupAlarmAuthError:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Failed to fetch organizations")
                errors["base"] = "cannot_connect"
            else:
                # One entry per GroupAlarm account.
                await self.async_set_unique_id(user_id)
                self._abort_if_unique_id_configured()

                if not self._organizations:
                    return self.async_abort(reason="no_organizations")

                return await self.async_step_orgs()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_HUB_NAME): str,
                vol.Required(CONF_API_TOKEN): TEXT_PASSWORD,
                vol.Optional(CONF_ENABLE_APPOINTMENTS, default=False): bool,
            }),
            errors=errors,
        )

    async def async_step_orgs(self, user_input=None):
        used_orgs = set()

        for entry in self._async_current_entries():
            used_orgs.update(entry.options.get(CONF_ORGANIZATIONS, []))

        if user_input is not None:
            return self.async_create_entry(
                title=self._hub_name,
                data={
                    CONF_API_TOKEN: self._api_token,
                    CONF_HUB_NAME: self._hub_name,
                },
                options={
                    CONF_ORGANIZATIONS: [
                        int(x) for x in user_input[CONF_ORGANIZATIONS]
                    ],
                    CONF_ENABLE_APPOINTMENTS: self._enable_appointments,
                }
            )

        options = [
            {"label": org["name"], "value": str(org["id"])}
            for org in self._organizations
            if org["id"] not in used_orgs
        ]

        if not options:
            return self.async_abort(reason="already_configured")

        return self.async_show_form(
            step_id="orgs",
            data_schema=vol.Schema({
                vol.Required(CONF_ORGANIZATIONS): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            }),
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]):
        """GroupAlarm rejected the stored API token."""

        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        """Ask for a new API token and reload the integration with it."""

        errors = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            api_token = user_input[CONF_API_TOKEN].strip()
            api = GroupAlarmAPI(
                session=async_get_clientsession(self.hass),
                api_token=api_token,
            )

            try:
                await api.get_organizations()
                user_id = str((await api.get_user())["id"])
            except GroupAlarmAuthError:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Failed to check the new API token")
                errors["base"] = "cannot_connect"
            else:
                # Older entries get their unique ID on the next setup.
                if entry.unique_id and entry.unique_id != user_id:
                    return self.async_abort(reason="wrong_account")

                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_API_TOKEN: api_token},
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_TOKEN): TEXT_PASSWORD}),
            description_placeholders={"name": entry.title},
            errors=errors,
        )

    @staticmethod
    def async_get_options_flow(config_entry):
        from .options_flow import GroupAlarmOptionsFlow
        return GroupAlarmOptionsFlow()
