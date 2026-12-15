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


# what3words addresses: three words joined by dots, e.g. ///tisch.lampe.wald
# or "W3W: tisch.lampe.wald". Without a marker, every word needs at least
# 3 letters and the match must not be part of a URL, e-mail or domain.
_W3W_LETTERS = r"[^\W\d_]"
_W3W_WORD = rf"{_W3W_LETTERS}{{2,}}"
_W3W_MARKED = re.compile(
    rf"(?:///|\bw3w\b\s*:?\s*(?:///)?|\bwhat3words\b\s*:?\s*(?:///)?)"
    rf"\s*({_W3W_WORD}\.{_W3W_WORD}\.{_W3W_WORD})(?!\w|\.\w)",
    re.IGNORECASE,
)
_W3W_PLAIN = re.compile(
    rf"(?<![\w./@:-])({_W3W_LETTERS}{{3,}}\.{_W3W_LETTERS}{{3,}}\.{_W3W_LETTERS}{{3,}})(?![\w@]|\.\w)",
)
_TLDS = {"com", "net", "org", "info", "html", "php", "www", "gov", "edu", "jpg", "png", "pdf", "gif"}


def find_what3words(text: str | None) -> str | None:
    """Return the first what3words address in an alarm text (lower case)."""

    if not text:
        return None

    match = _W3W_MARKED.search(text)

    if not match:
        for candidate in _W3W_PLAIN.finditer(text):
            words = candidate.group(1).lower().split(".")
            if words[0] == "www" or words[-1] in _TLDS:
                continue
            match = candidate
            break

    if not match:
        return None

    return match.group(1).lower()


def what3words_url(address: str | None) -> str | None:
    return f"https://w3w.co/{address}" if address else None
