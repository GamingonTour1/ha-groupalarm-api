# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    GroupAlarmApiError,
    GroupAlarmAuthError,
    GroupAlarmRateLimitError,
)
from .const import DOMAIN, EVENT_AUTH_FAILED, EVENT_NEW_ALARM
from .utils import find_what3words, is_alarm_active

_LOGGER = logging.getLogger(__name__)

COMMENT_DELAY_SECONDS = 3

# Organizations, user and appointments change rarely; refresh them on this
# interval instead of on every (possibly very short) alarm poll.
SLOW_REFRESH_INTERVAL = timedelta(minutes=10)

# When the slow refresh fails, try again after this delay instead of waiting
# for the full SLOW_REFRESH_INTERVAL (and instead of retrying on every poll).
SLOW_REFRESH_RETRY = timedelta(minutes=1)

MIN_SCAN_INTERVAL = 1

# After errors both alarm paths slow down (doubling each time) up to this many
# seconds, and go back to normal speed with the first success. A Retry-After
# header of the server is honoured up to MAX_RETRY_AFTER.
MAX_BACKOFF = 60
MAX_RETRY_AFTER = 300


def backoff_seconds(base: float, failures: int, err: Exception | None = None) -> float:
    """Pause after `failures` errors in a row (0 = no pause)."""

    if failures <= 0:
        return 0.0

    delay = min(base * 2 ** (failures - 1), MAX_BACKOFF)

    if isinstance(err, GroupAlarmRateLimitError) and err.retry_after:
        delay = max(delay, min(err.retry_after, MAX_RETRY_AFTER))

    return delay

# The app device used for feedback is looked up again after this time, so a
# new phone is picked up without reloading the integration.
DEVICE_ID_TTL = timedelta(hours=1)

# Results of async_send_alarm_feedback (also returned by the action).
RESULT_SENT = "sent"
RESULT_ALREADY_ANSWERED = "already_answered"
RESULT_ALARM_CLOSED = "alarm_closed"
RESULT_ERROR = "error"

# Remember this many alarm IDs to fire the new-alarm event only once.
KNOWN_ALARMS_MAX = 200


def alarm_groups(alarm_resources) -> list[str]:
    """Names of the alarmed scenarios (alarm groups)."""

    if not isinstance(alarm_resources, dict):
        return []

    return [
        s.get("name")
        for s in alarm_resources.get("scenarios") or []
        if isinstance(s, dict) and s.get("name")
    ]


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
        alarmed_scan_interval: int = 0,
        config_entry=None,
    ):

        super().__init__(
            hass,
            logger=_LOGGER,
            config_entry=config_entry,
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
        self._device_id_fetched = None
        self._auth_failed_reported = False
        self.last_success: datetime | None = None
        self.last_error: str | None = None

        self._organizations = []
        self._appointments = {}
        self._alarm_cache = {}
        self._last_slow_refresh = None
        self._update_lock = asyncio.Lock()
        self._detail_error_logged: set[int] = set()

        # New-alarm detection shared by both alarm paths.
        self._known_alarm_ids: list[int] = []
        self._known_seeded = False

        # Second alarm path (GET /alarms/alarmed).
        self.alarmed_scan_interval = max(int(alarmed_scan_interval or 0), 0)
        self._alarmed_unsub = None
        self._alarmed_running = False
        self._alarmed_failures = 0
        self._alarmed_pause_until = None
        self._list_failures = 0
        self.alarmed_stats = {
            "enabled": self.alarmed_scan_interval > 0,
            "interval": self.alarmed_scan_interval,
            "polls": 0,
            "errors": 0,
            "last_error": None,
            "last_success": None,
            "detections": 0,
            "last_detection": None,
        }
        self.list_stats = {"detections": 0, "last_detection": None}

    # ------------------------------------------------------------------
    # New-alarm event
    # ------------------------------------------------------------------

    def _seed_known_alarms(self, alarm_ids) -> None:
        for alarm_id in alarm_ids:
            if alarm_id and alarm_id not in self._known_alarm_ids:
                self._known_alarm_ids.append(alarm_id)
        self._known_seeded = True

    @callback
    def _async_handle_new_alarm(self, alarm: dict, source: str) -> bool:
        """Fire EVENT_NEW_ALARM once per alarm, whichever path sees it first.

        Returns True when the alarm was new.
        """

        alarm_id = alarm.get("id")
        org_id = alarm.get("organizationID")

        if not alarm_id or alarm_id in self._known_alarm_ids:
            return False

        self._known_alarm_ids.append(alarm_id)
        del self._known_alarm_ids[:-KNOWN_ALARMS_MAX]

        if not is_alarm_active(alarm):
            # Seen for the first time but already closed (e.g. HA was down).
            return False

        stats = self.alarmed_stats if source == "alarmed" else self.list_stats
        stats["detections"] += 1
        stats["last_detection"] = datetime.now(UTC).isoformat()

        org = self.org_info.get(org_id, {})

        self.hass.bus.async_fire(
            EVENT_NEW_ALARM,
            {
                "alarm_id": alarm_id,
                "organization_id": org_id,
                "organization_name": org.get("name"),
                "keyword": (alarm.get("event") or {}).get("name"),
                "message": alarm.get("message"),
                "what3words": find_what3words(alarm.get("message")),
                "alarm_groups": alarm_groups(alarm.get("alarmResources")),
                "start_date": alarm.get("startDate"),
                "source": source,
            },
        )

        _LOGGER.info(
            "New GroupAlarm alarm %s for organization %s (detected via %s)",
            alarm_id,
            org_id,
            source,
        )

        return True

    # ------------------------------------------------------------------
    # Second alarm path: GET /alarms/alarmed
    # ------------------------------------------------------------------

    @callback
    def async_start_alarmed_polling(self) -> None:
        if self.alarmed_scan_interval <= 0 or self._alarmed_unsub:
            return

        self._alarmed_unsub = async_track_time_interval(
            self.hass,
            self._async_poll_alarmed,
            timedelta(seconds=self.alarmed_scan_interval),
            name=f"GroupAlarm {self.hub_name} alarmed poll",
            cancel_on_shutdown=True,
        )

    @callback
    def async_stop_alarmed_polling(self) -> None:
        if self._alarmed_unsub:
            self._alarmed_unsub()
            self._alarmed_unsub = None

    async def _async_poll_alarmed(self, _now=None) -> None:
        """Poll the alarms of the token owner across all organizations.

        Runs next to the normal per-organization polling. A new alarm of a
        selected organization fires the event at once and triggers an
        immediate refresh of all entities.
        """

        if (
            self._alarmed_running
            or not self._known_seeded
            or self._auth_failed_reported
            or (
                self._alarmed_pause_until is not None
                and datetime.now(UTC) < self._alarmed_pause_until
            )
        ):
            # After a rejected token the normal polling stops until the
            # entry is re-authenticated (and reloaded); so does this one.
            return

        self._alarmed_running = True
        stats = self.alarmed_stats

        try:
            alarms = await self.api.get_alarmed_alarms()
        except Exception as err:  # never affects the entities
            stats["errors"] += 1
            stats["last_error"] = str(err)
            self._alarmed_failures += 1
            self._alarmed_pause_until = datetime.now(UTC) + timedelta(
                seconds=backoff_seconds(
                    max(self.alarmed_scan_interval, 1), self._alarmed_failures, err
                )
            )
            _LOGGER.debug("GroupAlarm alarmed poll failed: %s", err)
            return
        finally:
            self._alarmed_running = False
            stats["polls"] += 1

        stats["last_success"] = datetime.now(UTC).isoformat()
        self._alarmed_failures = 0
        self._alarmed_pause_until = None

        new = False

        for alarm in alarms:
            if alarm.get("organizationID") not in self.orgs:
                continue

            if self._async_handle_new_alarm(alarm, "alarmed"):
                new = True

        if new:
            # Not async_request_refresh(): its debouncer can delay the update
            # by up to 10 s, which is far too long right after a new alarm.
            await self.async_refresh()

    async def async_get_device_id(self) -> int:
        """Return the app device ID used to send alarm feedback.

        GroupAlarm requires a deviceID for every feedback. We use the main
        device of the token owner and fall back to the first active device.
        """

        now = datetime.now(UTC)

        if (
            self.device_id
            and self._device_id_fetched
            and now - self._device_id_fetched < DEVICE_ID_TTL
        ):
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
        self._device_id_fetched = now
        return self.device_id

    @callback
    def async_invalidate_device_id(self) -> None:
        """Look up the app device again on the next feedback."""

        self.device_id = None
        self._device_id_fetched = None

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

    def get_alarm_by_id(self, alarm_id: int) -> dict | None:
        for org_data in (self.data or {}).get("organizations", {}).values():
            for alarm in org_data.get("alarms") or []:
                if alarm.get("id") == alarm_id:
                    return alarm
        return None

    async def async_send_alarm_feedback(
        self,
        alarm_id: int,
        response: bool,
        comment: str | None = None,
        distance: int | None = None,
        duration: int | None = None,
    ) -> dict:
        """Send feedback and return what happened.

        The result dict has "result" (sent, already_answered, alarm_closed,
        error), "success" and a human readable "message".
        """

        result = {
            "alarm_id": alarm_id,
            "response": bool(response),
        }

        known = self.get_alarm_by_id(alarm_id)

        if known and not is_alarm_active(known):
            return {
                **result,
                "success": False,
                "result": RESULT_ALARM_CLOSED,
                "message": "Alarm is already closed",
            }

        try:
            device_id = await self.async_get_device_id()

            await self.api.send_alarm_feedback(
                alarm_id=alarm_id,
                device_id=device_id,
                response=response,
                distance=distance,
                duration=duration,
            )
        except GroupAlarmApiError as err:
            if err.status != 409:
                # The device may be gone (e.g. new phone): look it up again.
                self.async_invalidate_device_id()
            if err.status == 409:
                return {
                    **result,
                    "success": False,
                    "result": RESULT_ALREADY_ANSWERED,
                    "message": "Feedback was already given and cannot be changed",
                }
            return {
                **result,
                "success": False,
                "result": RESULT_ERROR,
                "message": str(err),
            }
        except Exception as err:
            return {
                **result,
                "success": False,
                "result": RESULT_ERROR,
                "message": str(err) or err.__class__.__name__,
            }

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

        await self.async_refresh()

        return {
            **result,
            "success": True,
            "result": RESULT_SENT,
            "message": "Feedback sent",
        }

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
            if isinstance(entry, dict) and entry.get("userID") == user_id:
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
        except GroupAlarmAuthError:
            raise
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

            except (GroupAlarmAuthError, GroupAlarmRateLimitError):
                # Affects all appointments: keep the previous ones and retry.
                raise
            except Exception as err:
                _LOGGER.debug("Skipping appointment %s: %s", a.get("id"), err)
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

        try:
            latest_alarm = await self.api.get_alarm(alarm_id)
            if not isinstance(latest_alarm, dict):
                raise TypeError("alarm details are not an object")
        except (GroupAlarmAuthError, GroupAlarmRateLimitError):
            # Handled by the update itself (re-authentication, backoff).
            raise
        except Exception as err:
            # The alarm list was fine: do not make every entity unavailable
            # because the details of one alarm could not be loaded. Use the
            # previous details of this alarm or else its list entry, and try
            # again on the next poll.
            _LOGGER.log(
                logging.DEBUG
                if alarm_id in self._detail_error_logged
                else logging.WARNING,
                "Loading details of GroupAlarm alarm %s failed: %s",
                alarm_id,
                str(err) or err.__class__.__name__,
            )
            self._detail_error_logged.add(alarm_id)

            if cached and cached["id"] == alarm_id:
                return cached["alarm"]

            # Without a feedback list the own answer is UNKNOWN.
            fallback = {"feedback": None, **alarms[0]}
            fallback["selfFeedback"] = self._build_self_feedback(fallback)
            return fallback

        self._detail_error_logged.discard(alarm_id)
        latest_alarm["selfFeedback"] = self._build_self_feedback(latest_alarm)

        self._alarm_cache[org_id] = {
            "id": alarm_id,
            "alarm": latest_alarm,
            "list_end_date": alarms[0].get("endDate"),
            "fetched": now,
        }

        return latest_alarm

    async def _async_fetch_org(self, org_id: int, now: datetime) -> dict:
        alarms = await self.api.get_alarms(org_id)

        latest_alarm = await self._async_fetch_latest_alarm(org_id, alarms, now)

        return {"alarms": alarms, "latest_alarm": latest_alarm}

    def _detect_new_alarms_from_lists(self, organizations: dict) -> None:
        """First path: new alarm IDs in the per-organization alarm lists."""

        if not self._known_seeded:
            # Do not fire for alarms that already existed at startup.
            self._seed_known_alarms(
                alarm.get("id")
                for org_data in organizations.values()
                for alarm in org_data.get("alarms") or []
            )
            return

        for org_id, org_data in organizations.items():
            alarms = org_data.get("alarms") or []
            if not alarms:
                continue

            # Several alarms may have started since the last poll. Only look at
            # those above the first known one: an old alarm can move up into
            # the list when another one is deleted.
            newer = []
            for alarm in alarms:
                if alarm.get("id") in self._known_alarm_ids:
                    break
                newer.append(alarm)

            for alarm in reversed(newer[1:]):
                self._async_handle_new_alarm(
                    {"organizationID": org_id, **alarm}, "alarm_list"
                )

            latest = dict(org_data.get("latest_alarm") or alarms[0])
            latest.setdefault("organizationID", org_id)
            self._async_handle_new_alarm(latest, "alarm_list")

    async def _async_update_data(self):
        """Fetch data from GroupAlarm.

        Alarms are polled on every update (1 request per organization while
        idle, 2 while an alarm is new or active). Organizations, the user and
        appointments are refreshed only every SLOW_REFRESH_INTERVAL so that a
        short scan interval does not flood the API.
        """

        # The alarmed path and the feedback refresh at once, possibly while a
        # scheduled poll is still running. One at a time, so an older answer
        # can never overwrite a newer one.
        async with self._update_lock:
            return await self._async_update_data_locked()

    async def _async_update_data_locked(self):
        try:
            now = datetime.now(UTC)

            if self._slow_refresh_due(now):
                await self._async_refresh_slow_data_safe(now)

            result = {
                "organizations": {},
                "appointments": dict(self._appointments),
            }

            org_ids = [
                org["id"] for org in self._organizations if org["id"] in self.orgs
            ]

            # Query the organizations in parallel (shorter reaction time with
            # several organizations, and one slow organization does not delay
            # the others). Errors are raised after all of them finished.
            fetched = await asyncio.gather(
                *(self._async_fetch_org(org_id, now) for org_id in org_ids),
                return_exceptions=True,
            )

            for item in fetched:
                if isinstance(item, GroupAlarmAuthError):
                    raise item

            for item in fetched:
                if isinstance(item, BaseException):
                    raise item

            for org_id, org_data in zip(org_ids, fetched, strict=True):
                result["organizations"][org_id] = org_data

            self._detect_new_alarms_from_lists(result["organizations"])

            self._auth_failed_reported = False
            self._async_clear_auth_issue()
            self.last_success = datetime.now(UTC)
            self.last_error = None
            self._list_failures = 0
            self.update_interval = timedelta(
                seconds=max(int(self.scan_interval), MIN_SCAN_INTERVAL)
            )

            return result

        except GroupAlarmAuthError as err:
            self.last_error = "auth"
            self._async_report_auth_failed()
            raise ConfigEntryAuthFailed(
                "GroupAlarm rejected the API token, please re-authenticate"
            ) from err

        except Exception as err:
            self.last_error = str(err) or err.__class__.__name__
            self._list_failures += 1
            base = max(int(self.scan_interval), MIN_SCAN_INTERVAL)
            self.update_interval = timedelta(
                seconds=max(base, backoff_seconds(base, self._list_failures, err))
            )
            raise UpdateFailed(self.last_error) from err

    @callback
    def _async_report_auth_failed(self) -> None:
        """Fire EVENT_AUTH_FAILED once until the token works again."""

        if self._auth_failed_reported:
            return

        self._auth_failed_reported = True

        entry = self.config_entry
        if entry is not None:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"auth_failed_{entry.entry_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="auth_failed",
                translation_placeholders={"title": entry.title},
            )
        self.hass.bus.async_fire(
            EVENT_AUTH_FAILED,
            {
                "entry_id": entry.entry_id if entry else None,
                "title": entry.title if entry else self.hub_name,
            },
        )

    @callback
    def _async_clear_auth_issue(self) -> None:
        """Remove the repair issue once the token works again."""

        entry = self.config_entry
        if entry is not None:
            ir.async_delete_issue(self.hass, DOMAIN, f"auth_failed_{entry.entry_id}")
