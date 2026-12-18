"""Growth Engine settings, stored in the `settings` table under `growth:config`.

Defaults come from docs/growth/PLATFORM_POSTING_STRATEGY.md (Dutch audience, Europe/Amsterdam).
"""

from __future__ import annotations

import copy
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.models import Setting

KEY = "growth:config"
PLATFORMS = ("tiktok", "instagram", "youtube")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# Local-time windows used for learning which part of the day works. [start_hour, end_hour)
WINDOWS: dict[str, tuple[int, int]] = {
    "early_morning": (6, 9),
    "late_morning": (9, 12),
    "lunch": (12, 14),
    "afternoon": (14, 17),
    "early_evening": (17, 19),
    "evening": (19, 21),
    "late_evening": (21, 24),
    "night": (0, 6),
}

_WEEKDAY_TT = ["12:30", "19:30"]
DEFAULTS: dict = {
    "timezone": "Europe/Amsterdam",
    "scheduler_enabled": True,
    # The user must be able to submit the post link to Clip Army within `submission_window_h` hours,
    # so nothing is planned later than availability_end - submission_window_h.
    "availability": {"start": "08:00", "end": "23:00"},
    "submission_window_h": 3,
    "lead_minutes": 10,
    "exploration_rate": 0.2,
    "auto_apply_schedule": False,
    "platforms": {
        "tiktok": {
            "per_day": 2, "max_per_day": 3, "min_gap_h": 3,
            "schedule": {"mon": _WEEKDAY_TT, "tue": _WEEKDAY_TT, "wed": _WEEKDAY_TT, "thu": _WEEKDAY_TT,
                         "fri": ["12:30", "18:00"], "sat": ["11:00", "20:00"], "sun": ["10:00", "19:30"]},
        },
        "instagram": {
            "per_day": 1, "max_per_day": 2, "min_gap_h": 4,
            "schedule": {"mon": ["19:00"], "tue": ["19:00"], "wed": ["19:00"], "thu": ["19:00"], "fri": ["17:00"],
                         "sat": ["11:30"], "sun": ["20:00"]},
        },
        "youtube": {
            "per_day": 1, "max_per_day": 3, "min_gap_h": 3,
            "schedule": {"mon": ["17:30"], "tue": ["17:30"], "wed": ["17:30"], "thu": ["17:30"], "fri": ["16:00"],
                         "sat": ["12:00"], "sun": ["19:00"]},
        },
    },
}

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def window_of(hour: int) -> str:
    for name, (a, b) in WINDOWS.items():
        if a <= hour < b:
            return name
    return "night"


def hhmm(s: str) -> tuple[int, int]:
    m = _HHMM.match(s or "")
    if not m:
        raise ValueError(f"time must be HH:MM, got {s!r}")
    return int(m.group(1)), int(m.group(2))


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "schedule":
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def validate(cfg: dict) -> dict:
    """Raise ValueError on invalid settings; return the normalised config."""
    try:
        ZoneInfo(cfg["timezone"])
    except (ZoneInfoNotFoundError, ValueError, KeyError) as e:
        raise ValueError(f"unknown time zone {cfg.get('timezone')!r}") from e
    a0, a1 = hhmm(cfg["availability"]["start"]), hhmm(cfg["availability"]["end"])
    if a1 <= a0:
        raise ValueError("availability end must be after start")
    if not 0 <= float(cfg["exploration_rate"]) <= 0.5:
        raise ValueError("exploration_rate must be between 0 and 0.5")
    if not 0 <= float(cfg["submission_window_h"]) <= 12:
        raise ValueError("submission_window_h must be between 0 and 12")
    for p in PLATFORMS:
        pc = cfg["platforms"].get(p)
        if pc is None:
            raise ValueError(f"missing platform {p}")
        if not 0 <= int(pc["per_day"]) <= int(pc["max_per_day"]) <= 10:
            raise ValueError(f"{p}: need 0 <= per_day <= max_per_day <= 10")
        if not 0 <= float(pc["min_gap_h"]) <= 24:
            raise ValueError(f"{p}: min_gap_h must be 0-24")
        sched = pc.get("schedule") or {}
        for d in DAYS:
            times = sorted(set(sched.get(d) or []))
            for t in times:
                hhmm(t)
            sched[d] = times
        pc["schedule"] = sched
    return cfg


def get_config(db: Session) -> dict:
    row = db.get(Setting, KEY)
    return validate(_merge(DEFAULTS, row.value if row else {}))


def save_config(db: Session, patch: dict) -> dict:
    row = db.get(Setting, KEY)
    current = row.value if row else {}
    cfg = validate(_merge(DEFAULTS, _merge(current, patch)))
    if row is None:
        db.add(Setting(key=KEY, value=cfg))
    else:
        row.value = cfg
    return cfg
