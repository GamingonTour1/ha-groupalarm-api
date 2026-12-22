# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

import json
import logging

import aiohttp

_LOGGER = logging.getLogger(__name__)

BASE_URL = "https://app.groupalarm.com/api/v1"
APP_URL = f"{BASE_URL}/app"

# Without an explicit timeout aiohttp waits up to 5 minutes. A hanging request
# would then block the (very short) alarm polling for that long.
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)


# Error bodies can be whole HTML pages (proxy, Cloudflare). Keep only the start
# so exceptions, log lines and entity attributes stay small.
MAX_ERROR_TEXT = 200


class GroupAlarmApiError(Exception):
    """Error response from the GroupAlarm API."""

    def __init__(self, status: int, text: str):
        text = (text or "").strip()
        if len(text) > MAX_ERROR_TEXT:
            text = text[:MAX_ERROR_TEXT] + "…"
        super().__init__(f"GroupAlarm API error {status}: {text}")
        self.status = status
        self.text = text


class GroupAlarmRateLimitError(GroupAlarmApiError):
    """The API asked us to slow down (HTTP 429)."""

    def __init__(self, text: str, retry_after: float | None = None):
        super().__init__(429, text)
        self.retry_after = retry_after


def _retry_after_seconds(resp) -> float | None:
    """Seconds from a numeric Retry-After header, None if absent or not numeric."""

    try:
        return max(float(resp.headers.get("Retry-After", "")), 0.0)
    except (TypeError, ValueError):
        return None


class GroupAlarmAuthError(GroupAlarmApiError):
    """The API token was rejected (HTTP 401)."""

    def __init__(self):
        super().__init__(401, "Unauthorized - check API token")


class GroupAlarmAPI:

    def __init__(self, session: aiohttp.ClientSession, api_token: str):
        self.session = session
        self.api_token = api_token.strip()

    def _headers(self):
        return {
            "Accept": "application/json",
            "Personal-Access-Token": self.api_token,
            "API-TOKEN": self.api_token,
        }

    async def _get(self, url: str, params=None):

        async with self.session.get(
            url,
            headers=self._headers(),
            params=params,
            timeout=REQUEST_TIMEOUT,
        ) as resp:

            text = await resp.text()

            if resp.status == 401:
                raise GroupAlarmAuthError

            if resp.status == 429:
                _LOGGER.warning("GroupAlarm API asks to slow down (HTTP 429)")
                raise GroupAlarmRateLimitError(text, _retry_after_seconds(resp))

            if resp.status != 200:
                # The caller (coordinator) reports the error once; logging it
                # here as well would flood the log while the API is down.
                _LOGGER.debug("GroupAlarm API error %s: %s", resp.status, text[:500])
                raise GroupAlarmApiError(resp.status, text)

            try:
                return json.loads(text)
            except ValueError as err:
                # A 200 without JSON (maintenance or proxy page) must not look
                # like "no alarms": report it as an error instead.
                _LOGGER.debug("Invalid JSON response: %s", text[:500])
                raise GroupAlarmApiError(resp.status, f"Invalid JSON response: {text}") from err

    async def _post(self, url: str, payload: dict):

        headers = self._headers()
        headers["Content-Type"] = "application/json"

        async with self.session.post(
            url,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        ) as resp:

            text = await resp.text()

            if resp.status == 401:
                raise GroupAlarmAuthError

            if resp.status == 429:
                _LOGGER.warning("GroupAlarm API asks to slow down (HTTP 429)")
                raise GroupAlarmRateLimitError(text, _retry_after_seconds(resp))

            if resp.status not in (200, 201, 204):
                _LOGGER.debug("GroupAlarm API error %s: %s", resp.status, text[:500])
                raise GroupAlarmApiError(resp.status, text)

            return text

    async def get_organizations(self):
        url = f"{BASE_URL}/organizations"
        data = await self._get(url)

        if isinstance(data, list):
            return data

        if isinstance(data, dict):
            return data.get("organizations", [])

        return []

    async def get_alarms(self, org_id: int, limit: int = 10):
        url = f"{BASE_URL}/alarms"

        data = await self._get(
            url,
            params={"organization": org_id, "limit": limit},
        )

        if isinstance(data, list):
            return data

        return (data.get("alarms") if isinstance(data, dict) else None) or []

    async def get_alarmed_alarms(self, limit: int = 5):
        """Alarms the token owner was alarmed in, across all organizations.

        One request for all organizations. Only contains alarms that actually
        alarmed this user, so it complements (does not replace) get_alarms.
        """

        data = await self._get(
            f"{BASE_URL}/alarms/alarmed",
            params={"limit": limit},
        )

        if isinstance(data, list):
            return data

        return (data.get("alarms") if isinstance(data, dict) else None) or []

    async def get_alarm(self, alarm_id: int):
        return await self._get(f"{BASE_URL}/alarm/{alarm_id}")

    async def get_user(self):
        return await self._get(f"{BASE_URL}/user")

    async def get_appointment(self, appointment_id: int):
        return await self._get(f"{BASE_URL}/appointment/{appointment_id}")

    async def get_appointments(self, start: str, end: str, org_id: int | None = None, type_: str = "organization"):

        params = {
            "start": start,
            "end": end,
            "type": type_,
        }

        if org_id:
            params["organization_id"] = org_id

        data = await self._get(f"{BASE_URL}/appointments/calendar", params=params)

        if isinstance(data, list):
            return data

        return data.get("appointments", [])

    async def get_main_device(self):
        """Return the main app device of the token owner (needed for feedback)."""
        return await self._get(f"{APP_URL}/devices/main")

    async def get_devices(self, owner_id: int):
        data = await self._get(f"{APP_URL}/device", params={"owner_id": owner_id})

        if isinstance(data, list):
            return data

        return []

    async def send_alarm_feedback(
        self,
        alarm_id: int,
        device_id: int,
        response: bool,
        distance: int | None = None,
        duration: int | None = None,
    ):
        """Accept (response=True) or decline (response=False) an alarm."""

        payload = {
            "alarmID": int(alarm_id),
            "deviceID": int(device_id),
            "response": bool(response),
        }

        answer_data = {}

        if distance is not None:
            answer_data["distance"] = int(distance)

        if duration is not None:
            answer_data["duration"] = int(duration)

        if answer_data:
            payload["answerData"] = answer_data

        return await self._post(f"{APP_URL}/feedback", payload)

    async def send_alarm_comment(self, alarm_id: int, device_id: int, comment: str):
        """Attach a comment to the own alarm feedback."""

        return await self._post(
            f"{APP_URL}/feedback/comment",
            {
                "alarmID": int(alarm_id),
                "deviceID": int(device_id),
                "comment": comment,
            },
        )
