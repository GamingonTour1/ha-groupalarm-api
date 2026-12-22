"""Tests for v2.4.0: unique ID migration, re-auth, device ID cache, service routing."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.groupalarm.api import GroupAlarmApiError, GroupAlarmAuthError

from .test_v230 import API, ORG, OTHER_ORG, make_alarm, tick

OLD_IDS = {
    "sensor": ("feuerwehr_rodenberg_latest_alarm", "sensor.feuerwehr_rodenberg_latest_alarm"),
    "binary_sensor": ("feuerwehr_rodenberg_active", "binary_sensor.feuerwehr_rodenberg_active"),
    "button": ("feuerwehr_rodenberg_alarm_accept", "button.feuerwehr_rodenberg_accept_alarm"),
}


def make_entry(minor_version=2, org=ORG):
    return MockConfigEntry(
        domain="groupalarm",
        title="Jannis",
        version=1,
        minor_version=minor_version,
        data={"api_token": "t", "hub_name": "Jannis"},
        options={"organizations": [org], "enable_appointments": False,
                 "scan_interval": 30, "alarmed_scan_interval": 0},
    )


async def start(hass, entry):
    entry.add_to_hass(hass)
    with patch("custom_components.groupalarm.GroupAlarmAPI", API):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return API.inst


async def test_migrates_unique_ids_and_keeps_entity_ids(hass):
    entry = make_entry(minor_version=1)
    entry.add_to_hass(hass)

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("groupalarm", f"org_{ORG}")}
    )
    for domain, (unique_id, entity_id) in OLD_IDS.items():
        ent_reg.async_get_or_create(
            domain, "groupalarm", unique_id, config_entry=entry, device_id=device.id,
            suggested_object_id=entity_id.split(".", 1)[1],
        )
        ent_reg.async_update_entity(entity_id, labels={"groupalarm"})
    ent_reg.async_get_or_create(
        "calendar", "groupalarm", "groupalarm_jannis_calendar", config_entry=entry,
        suggested_object_id="groupalarm_jannis",
    )

    await start(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.minor_version == 2

    expected = {
        "sensor.feuerwehr_rodenberg_latest_alarm": f"org_{ORG}_latest_alarm",
        "binary_sensor.feuerwehr_rodenberg_active": f"org_{ORG}_active",
        "button.feuerwehr_rodenberg_accept_alarm": f"org_{ORG}_alarm_accept",
        "calendar.groupalarm_jannis": f"{entry.entry_id}_calendar",
    }
    for entity_id, unique_id in expected.items():
        reg = ent_reg.async_get(entity_id)
        assert reg is not None, entity_id
        assert reg.unique_id == unique_id
    assert ent_reg.async_get("sensor.feuerwehr_rodenberg_latest_alarm").labels == {"groupalarm"}

    # No duplicates were created next to the migrated entities
    entities = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    assert len(entities) == len({e.unique_id for e in entities}) == 7
    assert all(not e.entity_id.endswith("_2") for e in entities)
    assert hass.states.get("sensor.feuerwehr_rodenberg_latest_alarm").state == "100"


async def test_translated_names_keep_english_entity_ids(hass):
    await start(hass, make_entry())
    for entity_id in (
        "sensor.feuerwehr_rodenberg_latest_alarm",
        "binary_sensor.feuerwehr_rodenberg_active",
        "button.feuerwehr_rodenberg_accept_alarm",
        "button.feuerwehr_rodenberg_decline_alarm",
    ):
        assert hass.states.get(entity_id) is not None, entity_id
    state = hass.states.get("sensor.feuerwehr_rodenberg_latest_alarm")
    assert state.attributes["friendly_name"] == "Feuerwehr Rodenberg Latest alarm"


async def test_auth_failure_starts_reauth_and_fires_event_once(hass):
    events = async_capture_events(hass, "groupalarm_auth_failed")
    entry = make_entry()
    api = await start(hass, entry)

    async def denied(*a, **kw):
        raise GroupAlarmAuthError()

    api.get_alarms = denied
    await tick(hass, 31)
    await tick(hass, 31)

    assert len(events) == 1
    assert events[0].data == {"entry_id": entry.entry_id, "title": "Jannis"}
    flows = hass.config_entries.flow.async_progress_by_handler("groupalarm")
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]
    assert flows[0]["step_id"] == "reauth_confirm"


async def test_reauth_flow_updates_token(hass):
    entry = make_entry()
    await start(hass, entry)

    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    class Denied(API):
        async def get_organizations(self):
            raise GroupAlarmAuthError()

    with patch("custom_components.groupalarm.config_flow.GroupAlarmAPI", Denied):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_token": "wrong"}
        )
    assert result["errors"] == {"base": "invalid_auth"}

    with (
        patch("custom_components.groupalarm.config_flow.GroupAlarmAPI", API),
        patch("custom_components.groupalarm.GroupAlarmAPI", API),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_token": "new"}
        )
        await hass.async_block_till_done()
    assert result["type"] == "abort" and result["reason"] == "reauth_successful"
    assert entry.data["api_token"] == "new"
    assert entry.data["hub_name"] == "Jannis"
    assert entry.state is ConfigEntryState.LOADED


async def test_device_id_is_refetched_after_error_and_ttl(hass):
    entry = make_entry()
    api = await start(hass, entry)
    coordinator = hass.data["groupalarm"][entry.entry_id]
    calls = []
    devices = iter([{"id": 42}, {"id": 43}, {"id": 44}])

    async def main_device():
        device = next(devices)
        calls.append(device["id"])
        return device

    api.get_main_device = main_device
    api.org_alarms = [make_alarm(500)] + api.org_alarms
    await tick(hass, 31)

    assert (await coordinator.async_send_alarm_feedback(alarm_id=500, response=True))["success"]
    assert api.sent[-1]["device_id"] == 42

    # Feedback error: the device is looked up again next time
    api.feedback_error = GroupAlarmApiError(400, "device unknown")
    result = await coordinator.async_send_alarm_feedback(alarm_id=500, response=True)
    assert not result["success"]
    api.feedback_error = None
    await coordinator.async_send_alarm_feedback(alarm_id=500, response=True)
    assert api.sent[-1]["device_id"] == 43

    # After the TTL it is looked up again as well
    coordinator._device_id_fetched -= timedelta(hours=2)
    await coordinator.async_send_alarm_feedback(alarm_id=500, response=True)
    assert api.sent[-1]["device_id"] == 44
    assert calls == [42, 43, 44]


async def test_service_without_entity_picks_entry_that_knows_alarm(hass):
    first = make_entry()
    await start(hass, first)

    class Second(API):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.org_alarms = [make_alarm(777, end="2026-12-01T10:00:00Z", org=OTHER_ORG)]

        async def get_alarms(self, org_id, limit=10):
            return [dict(a) for a in self.org_alarms] if org_id == OTHER_ORG else []

    second = make_entry(org=OTHER_ORG)
    second.add_to_hass(hass)
    with patch("custom_components.groupalarm.GroupAlarmAPI", Second):
        await hass.config_entries.async_setup(second.entry_id)
        await hass.async_block_till_done()
    second_api = API.inst

    result = await hass.services.async_call(
        "groupalarm", "send_alarm_feedback", {"alarm_id": 777, "response": False},
        blocking=True, return_response=True,
    )
    assert result["result"] == "alarm_closed"
    assert second_api.sent == []

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "groupalarm", "send_alarm_feedback", {"alarm_id": 123456, "response": True},
            blocking=True,
        )


async def test_auth_failure_creates_and_clears_repair_issue(hass):
    from homeassistant.helpers import issue_registry as ir

    entry = make_entry()
    api = await start(hass, entry)
    good = api.get_alarms

    async def denied(*a, **kw):
        raise GroupAlarmAuthError()

    api.get_alarms = denied
    await tick(hass, 31)

    registry = ir.async_get(hass)
    issue = registry.async_get_issue("groupalarm", f"auth_failed_{entry.entry_id}")
    assert issue is not None
    assert issue.translation_key == "auth_failed"
    assert issue.severity == ir.IssueSeverity.ERROR

    # Completing re-auth reloads the entry; the first good refresh clears the issue.
    api.get_alarms = good
    with patch("custom_components.groupalarm.GroupAlarmAPI", API):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert registry.async_get_issue("groupalarm", f"auth_failed_{entry.entry_id}") is None


async def test_reachability_entities_and_alarm_attributes(hass):
    from homeassistant.helpers import entity_registry as er

    entry = make_entry()
    api = await start(hass, entry)
    reg = er.async_get(hass)
    reach = "binary_sensor.jannis_api_reachable"
    last = "sensor.jannis_last_successful_poll"
    assert reg.async_get(reach).unique_id == f"hub_{entry.entry_id}_api_reachable"
    assert reg.async_get(last).unique_id == f"hub_{entry.entry_id}_last_success"
    assert hass.states.get(reach).state == "on"
    assert hass.states.get(last).state not in ("unknown", "unavailable")

    async def broken(*a, **kw):
        raise GroupAlarmApiError(503, "down")

    api.get_alarms = broken
    await tick(hass, 31)
    state = hass.states.get(reach)
    assert state.state == "off"
    assert "down" in state.attributes["last_error"]
    assert hass.states.get(last).state not in ("unknown", "unavailable")


def test_backoff_seconds():
    from custom_components.groupalarm.api import GroupAlarmRateLimitError
    from custom_components.groupalarm.coordinator import backoff_seconds

    assert backoff_seconds(3, 0) == 0
    assert [backoff_seconds(3, n) for n in (1, 2, 3, 4, 5, 6)] == [3, 6, 12, 24, 48, 60]
    # A numeric Retry-After wins when it is longer, but is capped at 5 minutes.
    assert backoff_seconds(3, 1, GroupAlarmRateLimitError("x", 90)) == 90
    assert backoff_seconds(3, 1, GroupAlarmRateLimitError("x", 9999)) == 300
    assert backoff_seconds(3, 1, GroupAlarmRateLimitError("x", None)) == 3


async def test_alarmed_poll_pauses_after_errors_and_recovers(hass):
    entry = make_entry()
    entry.add_to_hass(hass)
    calls = []

    class Flaky(API):
        async def get_alarmed_alarms(self, limit=5):
            calls.append(1)
            if len(calls) <= 2:
                raise GroupAlarmApiError(503, "down")
            return []

    with patch("custom_components.groupalarm.GroupAlarmAPI", Flaky):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    coordinator = hass.data["groupalarm"][entry.entry_id]

    await coordinator._async_poll_alarmed()
    assert coordinator._alarmed_failures == 1
    n = len(calls)
    await coordinator._async_poll_alarmed()  # still paused: no request
    assert len(calls) == n

    coordinator._alarmed_pause_until = None
    await coordinator._async_poll_alarmed()
    assert coordinator._alarmed_failures == 2
    coordinator._alarmed_pause_until = None
    await coordinator._async_poll_alarmed()  # succeeds
    assert coordinator._alarmed_failures == 0
    assert coordinator._alarmed_pause_until is None


async def test_list_poll_slows_down_after_errors_and_recovers(hass):
    entry = make_entry()
    api = await start(hass, entry)
    coordinator = hass.data["groupalarm"][entry.entry_id]
    good = api.get_alarms

    async def broken(*a, **kw):
        raise GroupAlarmApiError(503, "down")

    api.get_alarms = broken
    await tick(hass, 31)
    assert coordinator.update_interval.total_seconds() == 30
    await tick(hass, 31)
    assert coordinator.update_interval.total_seconds() == 60

    api.get_alarms = good
    await tick(hass, 61)
    assert coordinator.update_interval.total_seconds() == 30
