# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

DOMAIN = "groupalarm"

CONF_API_TOKEN = "api_token"
CONF_HUB_NAME = "hub_name"
CONF_ORGANIZATIONS = "organizations"

CONF_SCAN_INTERVAL = "scan_interval"
CONF_APPOINTMENT_LOOKAHEAD_DAYS = "appointment_lookahead_days"

CONF_ENABLE_APPOINTMENTS = "enable_appointments"

DEFAULT_SCAN_INTERVAL = 30
DEFAULT_APPOINTMENT_LOOKAHEAD_DAYS = 30
# Second alarm path: GET /alarms/alarmed (one request for all organizations),
# polled on its own interval next to the per-organization alarm lists.
# 0 switches it off.
CONF_ALARMED_SCAN_INTERVAL = "alarmed_scan_interval"
DEFAULT_ALARMED_SCAN_INTERVAL = 2

EVENT_NEW_ALARM = "groupalarm_new_alarm"
# Fired once when GroupAlarm rejects the API token (re-authentication needed).
EVENT_AUTH_FAILED = "groupalarm_auth_failed"
