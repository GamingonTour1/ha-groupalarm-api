"""Tests for v2.3.0: second alarm path, new-alarm event, feedback result, diagnostics."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

import custom_components.groupalarm  # noqa: F401
from custom_components.groupalarm.api import GroupAlarmApiError

ORG = 13955
OTHER_ORG = 999
USER = 164132


def make_alarm(alarm_id, end=None, org=ORG, self_state="WAITING"):
    return {
        "id": alarm_id, "organizationID": org,
        "startDate": "2026-12-15T17:00:00Z", "endDate": end,
        "creatorName": "Leitstelle", "message": "Text ///tisch.lampe.wald", "event": {"name": "T-VUK1"},
        "alarmResources": {"scenarios": [{"name": "03_ROD Rüstzug 1"}]},
        "feedback": [{"userID": USER, "feedback": False, "state": self_state}],
    }


class API:
    def __init__(self, *a, **kw):
        self.org_alarms = [make_alarm(100, end="2026-12-01T10:00:00Z")]
        self.alarmed = list(self.org_alarms)
        self.alarmed_calls = 0
        self.feedback_error = None
        self.sent = []
        API.inst = self

    async def get_organizations(self):
        return [{"id": ORG, "name": "Feuerwehr Rodenberg"}, {"id": OTHER_ORG, "name": "Andere"}]

    async def get_user(self):
        return {"id": USER}

    async def get_alarms(self, org_id, limit=10):
        return [dict(a) for a in self.org_alarms] if org_id == ORG else []

    async def get_alarm(self, alarm_id):
        return next(dict(a) for a in self.org_alarms if a["id"] == alarm_id)

    async def get_alarmed_alarms(self, limit=5):
        self.alarmed_calls += 1
        return [dict(a) for a in self.alarmed]

    async def get_main_device(self):
        return {"id": 42}

    async def send_alarm_feedback(self, **kw):
        if self.feedback_error:
            raise self.feedback_error
        self.sent.append(kw)

    async def send_alarm_comment(self, **kw):
        pass


async def setup(hass, alarmed=2, scan=30):
    entry = MockConfigEntry(
        domain="groupalarm",
        data={"api_token": "t", "hub_name": "Jannis"},
        options={"organizations": [ORG], "enable_appointments": False,
                 "scan_interval": scan, "alarmed_scan_interval": alarmed},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.groupalarm.GroupAlarmAPI", API):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, API.inst


async def tick(hass, seconds):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_no_event_for_existing_alarm_at_startup(hass):
    events = async_capture_events(hass, "groupalarm_new_alarm")
    await setup(hass)
    await tick(hass, 3)
    assert events == []


async def test_alarmed_path_detects_first_and_fires_once(hass):
    events = async_capture_events(hass, "groupalarm_new_alarm")
    entry, api = await setup(hass, alarmed=2, scan=30)

    # New alarm appears; only the fast path runs within the next 3 s
    new = make_alarm(200)
    api.alarmed = [new] + api.alarmed
    api.org_alarms = [new] + api.org_alarms
    await tick(hass, 3)

    assert len(events) == 1
    data = events[0].data
    assert data["alarm_id"] == 200 and data["source"] == "alarmed"
    assert data["keyword"] == "T-VUK1" and data["organization_name"] == "Feuerwehr Rodenberg"
    assert data["alarm_groups"] == ["03_ROD Rüstzug 1"]
    assert data["what3words"] == "tisch.lampe.wald"
    attrs = hass.states.get("sensor.feuerwehr_rodenberg_latest_alarm").attributes
    assert attrs["what3words"] == "tisch.lampe.wald"
    assert attrs["what3wordsUrl"] == "https://w3w.co/tisch.lampe.wald"
    # it also triggered an immediate refresh of the entities
    assert hass.states.get("sensor.feuerwehr_rodenberg_latest_alarm").state == "200"
    assert hass.states.get("binary_sensor.feuerwehr_rodenberg_active").state == "on"

    # normal polling later sees the same alarm: no second event
    await tick(hass, 35)
    assert len(events) == 1


async def test_list_path_still_works_without_alarmed(hass):
    events = async_capture_events(hass, "groupalarm_new_alarm")
    entry, api = await setup(hass, alarmed=0, scan=5)
    api.org_alarms = [make_alarm(300)] + api.org_alarms
    await tick(hass, 6)
    assert [e.data["source"] for e in events] == ["alarm_list"]
    assert api.alarmed_calls == 0


async def test_alarm_list_path_when_not_personally_alarmed(hass):
    # Alarm of the organization that did not alarm this user: only the list sees it
    events = async_capture_events(hass, "groupalarm_new_alarm")
    entry, api = await setup(hass, alarmed=2, scan=5)
    api.org_alarms = [make_alarm(400)] + api.org_alarms
    await tick(hass, 3)
    assert events == []
    await tick(hass, 6)
    assert [e.data["alarm_id"] for e in events] == [400]


async def test_other_org_and_closed_alarms_ignored(hass):
    events = async_capture_events(hass, "groupalarm_new_alarm")
    entry, api = await setup(hass)
    api.alarmed = [make_alarm(500, org=OTHER_ORG), make_alarm(501, end="2026-12-01T00:00:00Z")]
    await tick(hass, 3)
    assert events == []


async def test_alarmed_errors_do_not_affect_entities(hass):
    entry, api = await setup(hass)

    async def boom(limit=5):
        raise TimeoutError

    api.get_alarmed_alarms = boom
    await tick(hass, 3)
    assert hass.states.get("sensor.feuerwehr_rodenberg_latest_alarm").state == "100"
    coordinator = hass.data["groupalarm"][entry.entry_id]
    assert coordinator.alarmed_stats["errors"] >= 1


async def test_buttons_only_while_waiting(hass):
    entry, api = await setup(hass, scan=5)
    api.org_alarms = [make_alarm(600)]
    await tick(hass, 6)
    assert hass.states.get("button.feuerwehr_rodenberg_accept_alarm").state != "unavailable"

    api.org_alarms = [make_alarm(600, self_state="RESPONDED")]
    await tick(hass, 12)
    assert hass.states.get("button.feuerwehr_rodenberg_accept_alarm").state == "unavailable"


async def test_feedback_action_returns_result(hass):
    entry, api = await setup(hass, scan=5)
    api.org_alarms = [make_alarm(700)]
    await tick(hass, 6)

    async def call(**data):
        return await hass.services.async_call(
            "groupalarm", "send_alarm_feedback",
            {"entity_id": "sensor.feuerwehr_rodenberg_latest_alarm", "response": True, **data},
            blocking=True, return_response=True,
        )

    r = await call()
    assert r["success"] and r["result"] == "sent" and r["alarm_id"] == 700

    api.feedback_error = GroupAlarmApiError(409, "Rückmeldung wurde bereits erfolgreich bearbeitet")
    r = await call()
    assert not r["success"] and r["result"] == "already_answered"

    api.feedback_error = GroupAlarmApiError(500, "boom")
    r = await call()
    assert r["result"] == "error" and "500" in r["message"]

    api.feedback_error = None
    api.org_alarms = [make_alarm(700, end="2026-12-01T00:00:00Z")]
    await tick(hass, 12)
    r = await call()
    assert r["result"] == "alarm_closed"
    assert len(api.sent) == 1

    # without return_response an error still raises
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "groupalarm", "send_alarm_feedback",
            {"entity_id": "sensor.feuerwehr_rodenberg_latest_alarm", "response": True},
            blocking=True,
        )


async def test_diagnostics_redacts_token(hass):
    from custom_components.groupalarm.diagnostics import async_get_config_entry_diagnostics

    entry, api = await setup(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"]["data"]["api_token"] == "**REDACTED**"
    assert diag["coordinator"]["alarmed_path"]["enabled"] is True
    assert diag["organizations"][ORG]["latest_in_list"]["id"] == 100
    assert "message" not in diag["organizations"][ORG]["latest_in_list"]
