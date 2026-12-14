# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Lennox Matzerath (GamingonTour1)

from datetime import datetime, timezone
import re


def slugify(value: str) -> str:

    value = value.lower()

    value = re.sub(
        r"[^a-z0-9]+",
        "_",
        value,
    )

    value = re.sub(
        r"_+",
        "_",
        value,
    )

    return value.strip("_")


def is_alarm_active(alarm: dict | None) -> bool:
    """An alarm is active while it has no endDate or the endDate is in the future."""

    if not alarm:
        return False

    end_date = alarm.get("endDate")

    if not end_date:
        return True

    try:
        end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
    except ValueError:
        return False

    return datetime.now(timezone.utc) < end_dt
