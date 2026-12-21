"""Tests for the v2.2.2 bug fixes (run: pip install -r requirements_test.txt && pytest)."""
import custom_components.groupalarm  # noqa
import custom_components.groupalarm.options_flow  # noqa
from datetime import timedelta
from unittest.mock import patch

from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

ORG = 13955
USER = 164132


class FakeAPI:
    def __init__(self, *a, **kw):
        self.alarm_end = None
        self.detail_calls = 0
        self.fail_orgs = False
        FakeAPI.inst = self

    async def get_organizations(self):
        if self.fail_orgs:
            raise Exception("boom")
        return [{"id": ORG, "name": "Umweltschutzeinheit"}]

    async def get_user(self):
        return {"id": USER}

    def _alarm(self):
        return {
            "id": 7041760, "startDate": "2026-12-14T17:00:06.042Z", "endDate": self.alarm_end,
            "creatorName": "Probe", "message": "Test", "event": {"name": "Probealarm!"},
            "alarmResources": {"scenarios": [{"name": "USE Gesamt", "big": "x" * 20000}]},
            "feedback": [
                {"userID": USER, "feedback": False, "state": "WAITING"},
                {"userID": 1, "feedback": True, "state": "RESPONDED"},
                {"userID": 2, "feedback": False, "state": "RESPONDED"},
            ],
        }

    async def get_alarms(self, org_id, limit=10):
        return [self._alarm()]

    async def get_alarm(self, alarm_id):
        self.detail_calls += 1
        return self._alarm()

    async def get_appointments(self, **kw):
        return []


async def _setup(hass, api_cls=FakeAPI):
    entry = MockConfigEntry(
        domain="groupalarm",
        data={"api_token": "t", "hub_name": "Jannis"},
        options={"organizations": [ORG], "enable_appointments": False, "scan_interval": 5},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.groupalarm.GroupAlarmAPI", api_cls):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def _tick(hass, seconds=6):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_alarm_end_detected_on_next_poll(hass):
    with patch("custom_components.groupalarm.GroupAlarmAPI", FakeAPI):
        await _setup(hass)
        api = FakeAPI.inst
        assert hass.states.get("binary_sensor.umweltschutzeinheit_active").state == "on"
        assert hass.states.get("button.umweltschutzeinheit_accept_alarm").state != "unavailable"

        api.alarm_end = (dt_util.utcnow() - timedelta(seconds=1)).isoformat()
        await _tick(hass)
        assert hass.states.get("binary_sensor.umweltschutzeinheit_active").state == "off"
        assert hass.states.get("button.umweltschutzeinheit_accept_alarm").state == "unavailable"
        attrs = hass.states.get("sensor.umweltschutzeinheit_latest_alarm").attributes
        assert attrs["endDate"] == api.alarm_end

        # inactive alarm: details are cached, no refetch on each poll
        calls = api.detail_calls
        await _tick(hass, 12)
        await _tick(hass, 18)
        assert api.detail_calls == calls


async def test_attributes_summary_and_unrecorded(hass):
    with patch("custom_components.groupalarm.GroupAlarmAPI", FakeAPI):
        await _setup(hass)
    st = hass.states.get("sensor.umweltschutzeinheit_latest_alarm")
    assert st.attributes["feedbackSummary"] == {"positive": 1, "negative": 1, "waiting": 1}
    assert st.attributes["alarmGroups"] == ["USE Gesamt"]
    assert st.attributes["selfFeedback"]["state"] == "WAITING"
    from custom_components.groupalarm.sensor import GroupAlarmLatestSensor

    assert {"feedback", "alarmResources"} <= GroupAlarmLatestSensor._Entity__combined_unrecorded_attributes


async def test_reload_keeps_device_and_entity_settings(hass):
    with patch("custom_components.groupalarm.GroupAlarmAPI", FakeAPI):
        entry = await _setup(hass)
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
        e = ent_reg.async_get("sensor.umweltschutzeinheit_latest_alarm")
        ent_reg.async_update_entity(e.entity_id, labels={"mylabel"})
        dev_id = e.device_id

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

        e2 = ent_reg.async_get("sensor.umweltschutzeinheit_latest_alarm")
        assert e2.id == e.id and e2.labels == {"mylabel"} and e2.device_id == dev_id
        assert dev_reg.async_get(dev_id) is not None

        # deselecting the org removes its device
        hass.config_entries.async_update_entry(entry, options={**entry.options, "organizations": []})
        await hass.async_block_till_done()
        assert dev_reg.async_get(dev_id) is None


async def test_slow_refresh_failure_keeps_polling(hass, freezer):
    with patch("custom_components.groupalarm.GroupAlarmAPI", FakeAPI):
        await _setup(hass)
        api = FakeAPI.inst
        api.fail_orgs = True
        freezer.tick(timedelta(minutes=11))
        await _tick(hass, 1)
        assert api.fail_orgs
        assert hass.states.get("sensor.umweltschutzeinheit_latest_alarm").state == "7041760"
        assert hass.states.get("binary_sensor.umweltschutzeinheit_active").state == "on"


async def test_options_min_scan_interval(hass):
    with patch("custom_components.groupalarm.GroupAlarmAPI", FakeAPI), \
         patch("custom_components.groupalarm.options_flow.GroupAlarmAPI", FakeAPI):
        entry = await _setup(hass)
        result = await hass.config_entries.options.async_init(entry.entry_id)
        import pytest
        import voluptuous as vol
        with pytest.raises(vol.Invalid):
            await hass.config_entries.options.async_configure(
                result["flow_id"],
                {"organizations": [str(ORG)], "enable_appointments": False,
                 "scan_interval": 0, "appointment_lookahead_days": 30},
            )


class FeedbackAPI(FakeAPI):
    sent = []

    async def get_main_device(self):
        return {"id": 42}

    async def send_alarm_feedback(self, **kw):
        FeedbackAPI.sent.append(("feedback", kw))

    async def send_alarm_comment(self, **kw):
        FeedbackAPI.sent.append(("comment", kw))


async def test_feedback_service_and_button(hass):
    FeedbackAPI.sent = []
    with patch("custom_components.groupalarm.GroupAlarmAPI", FeedbackAPI), \
         patch("custom_components.groupalarm.coordinator.COMMENT_DELAY_SECONDS", 0):
        await _setup(hass, FeedbackAPI)
        await hass.services.async_call(
            "groupalarm", "send_alarm_feedback",
            {"entity_id": "sensor.umweltschutzeinheit_latest_alarm", "response": False, "comment": "Test"},
            blocking=True,
        )
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.umweltschutzeinheit_accept_alarm"}, blocking=True,
        )
    kinds = [k for k, _ in FeedbackAPI.sent]
    assert kinds == ["feedback", "comment", "feedback"]
    assert FeedbackAPI.sent[0][1]["alarm_id"] == 7041760 and FeedbackAPI.sent[0][1]["device_id"] == 42
    assert FeedbackAPI.sent[0][1]["response"] is False and FeedbackAPI.sent[2][1]["response"] is True


async def test_recorded_attributes_fit_recorder_limit(hass):
    import json

    from custom_components.groupalarm.sensor import GroupAlarmLatestSensor

    class BigAPI(FakeAPI):
        def _alarm(self):
            a = super()._alarm()
            a["feedback"] = [{"userID": i, "feedback": i % 2 == 0, "state": "RESPONDED",
                              "responseTime": "2026-12-14T17:00:20Z", "userDistance": 0,
                              "userDuration": 0, "userComment": None} for i in range(200)]
            return a

    await _setup(hass, BigAPI)
    st = hass.states.get("sensor.umweltschutzeinheit_latest_alarm")
    unrecorded = GroupAlarmLatestSensor._Entity__combined_unrecorded_attributes
    recorded = {k: v for k, v in st.attributes.items() if k not in unrecorded}
    assert len(json.dumps(recorded)) < 16384
    assert len(json.dumps(dict(st.attributes))) > 16384
    assert st.attributes["feedbackSummary"]["positive"] == 100


async def test_new_alarm_and_api_error_recovery(hass):
    with patch("custom_components.groupalarm.GroupAlarmAPI", FakeAPI):
        await _setup(hass)
        api = FakeAPI.inst
        api.alarm_end = (dt_util.utcnow() - timedelta(seconds=1)).isoformat()
        await _tick(hass)
        assert hass.states.get("binary_sensor.umweltschutzeinheit_active").state == "off"

        # API error -> unavailable, then recovery with a brand new alarm
        async def boom(*a, **kw):
            raise TimeoutError
        api.get_alarms = boom
        await _tick(hass, 12)
        assert hass.states.get("sensor.umweltschutzeinheit_latest_alarm").state == "unavailable"

        new = api._alarm()
        new.update(id=7050000, endDate=None)
        async def alarms(*a, **kw):
            return [new]
        async def detail(alarm_id):
            return dict(new)
        api.get_alarms, api.get_alarm = alarms, detail
        await _tick(hass, 18)
        assert hass.states.get("sensor.umweltschutzeinheit_latest_alarm").state == "7050000"
        assert hass.states.get("binary_sensor.umweltschutzeinheit_active").state == "on"
