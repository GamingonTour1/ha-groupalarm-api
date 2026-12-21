"""Tests for v2.7.1: HTTP layer, failing details, config and options flow."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.groupalarm.api import (
    BASE_URL,
    GroupAlarmAPI,
    GroupAlarmApiError,
    GroupAlarmAuthError,
    GroupAlarmRateLimitError,
)
from custom_components.groupalarm.calendar import GroupAlarmCalendar
from custom_components.groupalarm.utils import is_alarm_active

from .test_v230 import API, ORG, make_alarm, setup, tick
from .test_v240 import make_entry, start

ALARMS_URL = f"{BASE_URL}/alarms"
FLOW_API = "custom_components.groupalarm.config_flow.GroupAlarmAPI"
OPTIONS_API = "custom_components.groupalarm.options_flow.GroupAlarmAPI"


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (200, "<html>maintenance</html>", GroupAlarmApiError),
        (200, "", GroupAlarmApiError),
        (401, "", GroupAlarmAuthError),
        (429, "slow down", GroupAlarmRateLimitError),
        (503, "x" * 5000, GroupAlarmApiError),
    ],
)
async def test_http_errors(hass, aioclient_mock, status, body, error):
    aioclient_mock.get(ALARMS_URL, status=status, text=body)
    api = GroupAlarmAPI(async_get_clientsession(hass), "t")
    with pytest.raises(error) as err:
        await api.get_alarms(1)
    assert len(str(err.value)) < 300


async def test_http_success(hass, aioclient_mock):
    aioclient_mock.get(ALARMS_URL, text='{"alarms": [{"id": 1}]}')
    api = GroupAlarmAPI(async_get_clientsession(hass), "t")
    assert await api.get_alarms(1) == [{"id": 1}]


async def test_new_alarm_with_failing_details_uses_list_entry(hass):
    events = async_capture_events(hass, "groupalarm_new_alarm")
    _, api = await setup(hass, alarmed=0, scan=5)
    api.org_alarms = [make_alarm(200)] + api.org_alarms

    async def broken(alarm_id):
        raise GroupAlarmApiError(500, "boom")

    api.get_alarm = broken
    await tick(hass, 6)

    assert [e.data["alarm_id"] for e in events] == [200]
    state = hass.states.get("sensor.feuerwehr_rodenberg_latest_alarm")
    assert state.state == "200"
    assert state.attributes["keyword"] == "T-VUK1"
    assert hass.states.get("binary_sensor.feuerwehr_rodenberg_active").state == "on"


async def test_rate_limited_details_still_back_off(hass):
    entry, api = await setup(hass, alarmed=0, scan=5)
    api.org_alarms = [make_alarm(200)] + api.org_alarms

    async def limited(alarm_id):
        raise GroupAlarmRateLimitError("", 120)

    api.get_alarm = limited
    coordinator = hass.data["groupalarm"][entry.entry_id]
    await coordinator.async_refresh()
    assert coordinator.update_interval == timedelta(seconds=120)


async def test_two_new_alarms_between_polls_fire_both(hass):
    events = async_capture_events(hass, "groupalarm_new_alarm")
    _, api = await setup(hass, alarmed=0, scan=5)
    # 50 is an old, never closed alarm that moves up into the list.
    api.org_alarms = [make_alarm(201), make_alarm(200), *api.org_alarms, make_alarm(50)]
    await tick(hass, 6)
    assert [e.data["alarm_id"] for e in events] == [200, 201]


async def test_updates_do_not_overlap(hass):
    entry, api = await setup(hass, alarmed=0)
    coordinator = hass.data["groupalarm"][entry.entry_id]
    running = peak = 0
    original = api.get_alarms

    async def slow(*args, **kwargs):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0)
        running -= 1
        return await original(*args, **kwargs)

    api.get_alarms = slow
    await asyncio.gather(coordinator.async_refresh(), coordinator.async_refresh())
    assert peak == 1


async def test_timeout_has_a_message(hass):
    entry, api = await setup(hass, alarmed=0)

    async def timeout(*args, **kwargs):
        raise TimeoutError

    api.get_alarms = timeout
    with pytest.raises(UpdateFailed, match="TimeoutError"):
        await hass.data["groupalarm"][entry.entry_id]._async_update_data()


def test_alarm_active_with_naive_end_date():
    now = datetime.now(UTC).replace(tzinfo=None)
    assert is_alarm_active({"endDate": (now + timedelta(hours=1)).isoformat()})
    assert not is_alarm_active({"endDate": (now - timedelta(hours=1)).isoformat()})


async def _start_user_flow(hass):
    result = await hass.config_entries.flow.async_init(
        "groupalarm", context={"source": "user"}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"hub_name": "Jannis", "api_token": "t"}
    )


async def test_user_flow_creates_entry_once_per_account(hass):
    with patch(FLOW_API, API), patch("custom_components.groupalarm.GroupAlarmAPI", API):
        result = await _start_user_flow(hass)
        assert result["step_id"] == "orgs"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"organizations": [str(ORG)]}
        )
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()

        result = await _start_user_flow(hass)
    assert (result["type"], result["reason"]) == ("abort", "already_configured")


async def test_old_entry_gets_unique_id_and_reauth_rejects_other_account(hass):
    entry = make_entry()
    await start(hass, entry)
    assert entry.unique_id

    class Other(API):
        async def get_user(self):
            return {"id": 999}

    result = await entry.start_reauth_flow(hass)
    with patch(FLOW_API, Other):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_token": "other"}
        )
    assert (result["type"], result["reason"]) == ("abort", "wrong_account")
    assert entry.data["api_token"] == "t"


async def test_options_can_be_saved_while_api_is_down(hass):
    entry = make_entry()
    await start(hass, entry)

    class Down(API):
        async def get_organizations(self):
            raise GroupAlarmApiError(503, "down")

    with patch(OPTIONS_API, Down), patch("custom_components.groupalarm.GroupAlarmAPI", API):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"organizations": [str(ORG)], "scan_interval": 7}
        )
        await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert entry.options["scan_interval"] == 7


def test_calendar_skips_ended_appointments():
    now = datetime.now(UTC)

    def appointment(name, start, end):
        return {
            "name": name,
            "startDate": (now + timedelta(hours=start)).isoformat(),
            "endDate": (now + timedelta(hours=end)).isoformat(),
        }

    calendar = GroupAlarmCalendar.__new__(GroupAlarmCalendar)
    calendar.coordinator = SimpleNamespace(
        data={"appointments": {1: [appointment("old", -2, -1), appointment("next", 1, 2)]}}
    )
    assert calendar.event.summary == "next"
