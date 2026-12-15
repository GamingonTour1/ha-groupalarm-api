# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

from datetime import timedelta, datetime, timezone
import asyncio
import logging

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .utils import is_alarm_active

_LOGGER = logging.getLogger(__name__)

COMMENT_DELAY_SECONDS = 3

# Organizations, user and appointments change rarely; refresh them on this
# interval instead of on every (possibly very short) alarm poll.
SLOW_REFRESH_INTERVAL = timedelta(minutes=10)

# When the slow refresh fails, try again after this delay instead of waiting
# for the full SLOW_REFRESH_INTERVAL (and instead of retrying on every poll).
SLOW_REFRESH_RETRY = timedelta(minutes=1)

MIN_SCAN_INTERVAL = 1


class GroupAlarmCoordinator(DataUpdateCoordinator):

    def __init__(
        self,
        hass,
        api,
        hub_name: str,
        orgs: list[int],
        enable_appointments: bool,
        scan_interval: int = 30,
        appointment_lookahead_days: int = 30,
    ):

        super().__init__(
            hass,
            logger=_LOGGER,
            name=hub_name,
            update_interval=timedelta(
                seconds=max(int(scan_interval), MIN_SCAN_INTERVAL)
            ),
        )

        self.api = api
        self.hub_name = hub_name
        self.orgs = orgs
        self.enable_appointments = enable_appointments

        self.scan_interval = scan_interval
        self.lookahead_days = appointment_lookahead_days

        self.org_info = {}
        self.user_id = None
        self.device_id = None

        self._organizations = []
        self._appointments = {}
        self._alarm_cache = {}
        self._last_slow_refresh = None

    async def async_get_device_id(self) -> int:
        """Return the app device ID used to send alarm feedback.

        GroupAlarm requires a deviceID for every feedback. We use the main
        device of the token owner and fall back to the first active device.
        """

        if self.device_id:
            return self.device_id

        device = None

        try:
            device = await self.api.get_main_device()
        except Exception as err:
            _LOGGER.debug("No main device found: %s", err)

        if not device or not device.get("id"):

            if not self.user_id:
                user = await self.api.get_user()
                self.user_id = user["id"]

            devices = await self.api.get_devices(self.user_id)
            active = [d for d in devices if d.get("active")] or devices
            device = active[0] if active else None

        if not device or not device.get("id"):
            raise Exception(
                "No GroupAlarm app device found for this account - "
                "the GroupAlarm app must be installed on at least one phone"
            )

        self.device_id = int(device["id"])
        return self.device_id

    def get_latest_alarm_summary(self, org_id: int) -> dict | None:
        """Latest alarm as reported by the alarm list (fresh on every poll)."""

        org_data = (self.data or {}).get("organizations", {}).get(int(org_id))

        if not org_data or not org_data.get("alarms"):
            return None

        return org_data["alarms"][0]

    def is_org_alarm_active(self, org_id: int) -> bool:
        return is_alarm_active(self.get_latest_alarm_summary(org_id))

    def get_latest_alarm_id(self, org_id: int) -> int | None:
        alarm = self.get_latest_alarm_summary(org_id)
        return alarm.get("id") if alarm else None

    async def async_send_alarm_feedback(
        self,
        alarm_id: int,
        response: bool,
        comment: str | None = None,
        distance: int | None = None,
        duration: int | None = None,
    ):
        device_id = await self.async_get_device_id()

        await self.api.send_alarm_feedback(
            alarm_id=alarm_id,
            device_id=device_id,
            response=response,
            distance=distance,
            duration=duration,
        )

        if comment:
            # GroupAlarm accepts a comment right after the feedback with 200,
            # but drops it if the feedback is not stored yet. Wait briefly.
            await asyncio.sleep(COMMENT_DELAY_SECONDS)
            try:
                await self.api.send_alarm_comment(
                    alarm_id=alarm_id,
                    device_id=device_id,
                    comment=comment,
                )
            except Exception as err:  # feedback itself already succeeded
                _LOGGER.warning("Sending GroupAlarm comment failed: %s", err)

        # Force fresh alarm details so selfFeedback reflects the new answer.
        for org_id, cached in list(self._alarm_cache.items()):
            if cached["id"] == alarm_id:
                self._alarm_cache.pop(org_id, None)

        await self.async_request_refresh()

    def _build_self_feedback(self, alarm: dict):
        """Berechnet eigenes Feedback aus Alarmdaten"""

        if not alarm:
            return {
                "feedback": False,
                "state": "NO_ALARM",
                "responseTime": None,
                "duration": None,
                "comment": None,
            }

        feedback_list = alarm.get("feedback", [])
        user_id = self.user_id

        if not user_id or not isinstance(feedback_list, list):
            return {
                "feedback": False,
                "state": "UNKNOWN",
                "responseTime": None,
                "duration": None,
                "comment": None,
            }

        for entry in feedback_list:
            if entry.get("userID") == user_id:
                return {
                    "feedback": entry.get("feedback", False),
                    "state": entry.get("state", "UNKNOWN"),
                    "responseTime": entry.get("responseTime"),
                    "duration": entry.get("userDuration"),
                    "comment": entry.get("userComment"),
                }

        return {
            "feedback": False,
            "state": "NOT_ALARMED",
            "responseTime": None,
            "duration": None,
            "comment": None,
        }

    def _slow_refresh_due(self, now: datetime) -> bool:
        return (
            self._last_slow_refresh is None
            or now - self._last_slow_refresh >= SLOW_REFRESH_INTERVAL
        )

    async def _async_refresh_slow_data_safe(self, now: datetime) -> None:
        """Run the slow refresh without letting its errors stop alarm polling.

        Without any organizations loaded yet there is nothing to poll, so the
        error is raised in that case only.
        """

        try:
            await self._async_refresh_slow_data(now)
        except Exception as err:
            if not self._organizations:
                raise

            _LOGGER.warning(
                "Refreshing GroupAlarm organizations/appointments failed, "
                "keeping previous data: %s",
                err,
            )
            # Retry after SLOW_REFRESH_RETRY.
            self._last_slow_refresh = now - SLOW_REFRESH_INTERVAL + SLOW_REFRESH_RETRY

    async def _async_refresh_slow_data(self, now: datetime) -> None:
        """Refresh data that rarely changes: organizations, user, appointments."""

        organizations = await self.api.get_organizations()
        user = await self.api.get_user()

        self._organizations = organizations
        self.user_id = user["id"]

        for org in self._organizations:
            self.org_info[org["id"]] = org

        appointments = {}

        if self.enable_appointments:
            start = now.isoformat()
            end = (now + timedelta(days=self.lookahead_days)).isoformat()

            for org in self._organizations:
                org_id = org["id"]
                if org_id not in self.orgs:
                    continue
                appointments[org_id] = await self._async_fetch_appointments(
                    org_id, start, end
                )

        self._appointments = appointments
        self._last_slow_refresh = now

    async def _async_fetch_appointments(self, org_id: int, start: str, end: str):

        appointments = await self.api.get_appointments(
            start=start,
            end=end,
            org_id=org_id,
        )

        cleaned = []

        for a in appointments:

            try:
                full = await self.api.get_appointment(a["id"])

                participants = full.get("participants", [])

                is_participant = False
                feedback_value = None

                for p in participants:
                    if p.get("userID") == self.user_id:
                        is_participant = True
                        feedback_value = p.get("feedback", 0)
                        break

                if not is_participant:
                    continue

                if feedback_value == 2:
                    continue

                name = a.get("name", "")

                a["display_name"] = (
                    f"[?] {name}" if feedback_value == 0 else name
                )

                cleaned.append(a)

            except Exception:
                continue

        return cleaned

    async def _async_fetch_latest_alarm(self, org_id: int, alarms: list, now: datetime):
        """Return the latest alarm with details, reusing the cache when possible.

        Details (incl. feedback of all members) are only fetched again when a
        new alarm appears, while the alarm is active, when the alarm list
        reports a changed end date, or on the slow refresh.
        """

        if not alarms:
            self._alarm_cache.pop(org_id, None)
            return None

        alarm_id = alarms[0].get("id")
        cached = self._alarm_cache.get(org_id)

        if (
            cached
            and cached["id"] == alarm_id
            # The cached details may still be from while the alarm was running
            # (no endDate yet). Refetch as soon as the list reports another end
            # date, otherwise the alarm would look active until the cache expires.
            and cached.get("list_end_date") == alarms[0].get("endDate")
            and not is_alarm_active(alarms[0])
            and now - cached["fetched"] < SLOW_REFRESH_INTERVAL
        ):
            return cached["alarm"]

        latest_alarm = await self.api.get_alarm(alarm_id)
        latest_alarm["selfFeedback"] = self._build_self_feedback(latest_alarm)

        self._alarm_cache[org_id] = {
            "id": alarm_id,
            "alarm": latest_alarm,
            "list_end_date": alarms[0].get("endDate"),
            "fetched": now,
        }

        return latest_alarm

    async def _async_update_data(self):
        """Fetch data from GroupAlarm.

        Alarms are polled on every update (1 request per organization while
        idle, 2 while an alarm is new or active). Organizations, the user and
        appointments are refreshed only every SLOW_REFRESH_INTERVAL so that a
        short scan interval does not flood the API.
        """

        try:
            now = datetime.now(timezone.utc)

            if self._slow_refresh_due(now):
                await self._async_refresh_slow_data_safe(now)

            result = {
                "organizations": {},
                "appointments": dict(self._appointments),
            }

            for org in self._organizations:

                org_id = org["id"]

                if org_id not in self.orgs:
                    continue

                alarms = await self.api.get_alarms(org_id)

                latest_alarm = await self._async_fetch_latest_alarm(
                    org_id, alarms, now
                )

                result["organizations"][org_id] = {
                    "alarms": alarms,
                    "latest_alarm": latest_alarm,
                }

            return result

        except Exception as err:
            raise UpdateFailed(str(err)) from err