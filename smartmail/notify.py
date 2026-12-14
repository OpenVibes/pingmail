"""Account notification settings and the loud/quiet/none decision for each new mail."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .db import Invalid

PRIORITIES = ("urgent", "high", "normal", "low")
RANK = {"urgent": 3, "high": 2, "normal": 1, "low": 0, "never": 99}
NOTIFY_LEVELS = ("urgent", "high", "normal", "low", "never")
HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

DEFAULTS: dict[str, Any] = {
    "quiet_hours": {"on": False, "from": "23:00", "to": "07:30"},
    "digest": {"on": True, "at": "08:30"},
    "default_notify": "high",
    "auto_archive_low_days": 7,
}


def zone(name: str) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def merged(stored: dict[str, Any] | None) -> dict[str, Any]:
    s = stored or {}
    out = {
        "quiet_hours": {**DEFAULTS["quiet_hours"], **(s.get("quiet_hours") or {})},
        "digest": {**DEFAULTS["digest"], **(s.get("digest") or {})},
        "default_notify": s.get("default_notify", DEFAULTS["default_notify"]),
        "auto_archive_low_days": s.get("auto_archive_low_days", DEFAULTS["auto_archive_low_days"]),
    }
    return out


def validate_patch(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Applies a partial settings change; raises Invalid with a sentence on bad values."""
    out = merged(current)
    for k, v in (patch or {}).items():
        if k in ("quiet_hours", "digest"):
            if not isinstance(v, dict):
                raise Invalid(f"{k} must be an object.")
            for kk, vv in v.items():
                if kk == "on":
                    out[k]["on"] = bool(vv)
                elif kk in (("from", "to") if k == "quiet_hours" else ("at",)):
                    if not isinstance(vv, str) or not HHMM.match(vv):
                        raise Invalid(f"{k}.{kk} must be a time like 07:30.")
                    out[k][kk] = vv
                else:
                    raise Invalid(f"Unknown setting {k}.{kk}.")
        elif k == "default_notify":
            if v not in NOTIFY_LEVELS:
                raise Invalid("default_notify must be urgent, high, normal, low or never.")
            out[k] = v
        elif k == "auto_archive_low_days":
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 3650:
                raise Invalid("auto_archive_low_days must be a whole number of days from 0 to 3650.")
            out[k] = v
        else:
            raise Invalid(f"Unknown setting {k}.")
    return out


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_quiet_hours(settings: dict[str, Any], now: float, tz: str) -> bool:
    qh = merged(settings)["quiet_hours"]
    if not qh["on"]:
        return False
    local = datetime.fromtimestamp(now, zone(tz))
    m = local.hour * 60 + local.minute
    a, b = minutes(qh["from"]), minutes(qh["to"])
    if a == b:
        return False
    return a <= m < b if a < b else (m >= a or m < b)     # across midnight


def decide(priority: str, sender: dict[str, Any] | None, settings: dict[str, Any], now: float, tz: str) -> str:
    """'loud' | 'quiet' | 'none' for a new mail.

    - muted sender, or a priority below the sender's `notify` level (or `never`): none
    - urgent: loud (even in quiet hours)
    - high: loud, or quiet during quiet hours
    - normal/low (when the sender's level lets them through): quiet
    """
    if sender and sender.get("muted"):
        return "none"
    level = (sender or {}).get("notify") or merged(settings)["default_notify"]
    if level == "never" or RANK.get(priority, 1) < RANK.get(level, 2):
        return "none"
    if priority == "urgent":
        return "loud"
    if priority == "high":
        return "quiet" if in_quiet_hours(settings, now, tz) else "loud"
    return "quiet"
