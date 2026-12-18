"""Smart Publishing Scheduler.

Finds the next posting slot per platform in the audience's time zone, respecting daily caps,
minimum gaps, the user's availability (Clip Army needs the link within a few hours of posting)
and the campaign end date. A share of slots explores other time windows so the schedule can
learn (Thompson sampling on measured window performance).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.growth import config as gcfg
from app.growth.stats import thompson_pick
from app.models import Campaign, Clip, Moment, Publication

INACTIVE = ("failed", "blocked", "cancelled", "expired")


@dataclass
class Slot:
    at: datetime  # UTC
    local: datetime
    window: str
    explore: bool = False


def _rng(seed: str) -> np.random.Generator:
    return np.random.default_rng(int(hashlib.sha256(seed.encode()).hexdigest()[:12], 16))


def _bounds(cfg: dict) -> tuple[time, time]:
    """Earliest and latest local posting time (latest leaves room for the Clip Army submission)."""
    h0, m0 = gcfg.hhmm(cfg["availability"]["start"])
    h1, m1 = gcfg.hhmm(cfg["availability"]["end"])
    latest = datetime(2000, 1, 1, h1, m1) - timedelta(hours=float(cfg["submission_window_h"]))
    return time(h0, m0), latest.time()


def _explore_time(cfg: dict, day: date, tz: ZoneInfo, window_scores: dict[str, list[float]],
                  rng: np.random.Generator) -> tuple[datetime, str] | None:
    earliest, latest = _bounds(cfg)
    allowed = {}
    for name, (a, b) in gcfg.WINDOWS.items():
        lo, hi = max(a * 60, earliest.hour * 60 + earliest.minute), min(b * 60, latest.hour * 60 + latest.minute)
        if hi - lo >= 30:
            allowed[name] = (lo, hi)
    if not allowed:
        return None
    name = thompson_pick({k: window_scores.get(k, []) for k in allowed}, rng)
    lo, hi = allowed[name]
    minute = int(rng.integers(lo // 30, max(lo // 30 + 1, hi // 30))) * 30
    minute = min(max(minute, lo), hi)
    return datetime.combine(day, time(minute // 60, minute % 60), tz), name


def taken_times(db: Session, platform: str, start: datetime, end: datetime) -> list[datetime]:
    """Planned or actual posting moments on a platform (all accounts: one Clip Army account per platform)."""
    at = func.coalesce(Publication.scheduled_for, Publication.published_at)
    rows = db.scalars(select(at).where(Publication.platform == platform, Publication.status.not_in(INACTIVE),
                                       at.is_not(None), at >= start - timedelta(days=1), at <= end + timedelta(days=1)))
    return [r if r.tzinfo else r.replace(tzinfo=timezone.utc) for r in rows]


def find_slot(cfg: dict, platform: str, taken: list[datetime], now: datetime, *, explore: bool = False,
              window_scores: dict[str, list[float]] | None = None, rng: np.random.Generator | None = None,
              end_date: date | None = None, horizon_days: int = 14) -> Slot | None:
    tz = ZoneInfo(cfg["timezone"])
    pc = cfg["platforms"][platform]
    per_day, gap = int(pc["per_day"]), timedelta(hours=float(pc["min_gap_h"]))
    earliest, latest = _bounds(cfg)
    not_before = now + timedelta(minutes=int(cfg["lead_minutes"]))
    rng = rng or _rng(f"{platform}:{now.isoformat()}")
    local_today = now.astimezone(tz).date()
    if per_day <= 0:
        return None

    def ok(t_local: datetime) -> bool:
        t = t_local.astimezone(timezone.utc)
        if t < not_before or not (earliest <= t_local.time() <= latest):
            return False
        if end_date and t_local.date() > end_date:
            return False
        same_day = [x for x in taken if x.astimezone(tz).date() == t_local.date()]
        if len(same_day) >= per_day:
            return False
        return all(abs(x - t) >= gap for x in taken)

    for d in range(horizon_days):
        day = local_today + timedelta(days=d)
        if end_date and day > end_date:
            break
        if explore:
            ex = _explore_time(cfg, day, tz, window_scores or {}, rng)
            if ex and ok(ex[0]):
                return Slot(ex[0].astimezone(timezone.utc), ex[0], ex[1], explore=True)
        for s in pc["schedule"].get(gcfg.DAYS[day.weekday()], []):
            h, m = gcfg.hhmm(s)
            t_local = datetime.combine(day, time(h, m), tz)
            if ok(t_local):
                return Slot(t_local.astimezone(timezone.utc), t_local, gcfg.window_of(h))
    return None


def should_explore(cfg: dict, seed: str) -> bool:
    return float(_rng("explore:" + seed).random()) < float(cfg["exploration_rate"])


def reserve(db: Session, clip_id: str, platform: str, *, mode: str, account_id: str | None,
            now: datetime | None = None) -> Publication | None:
    """Create (or reuse) the clip's publication for `platform` in status `scheduled` at the next free slot.

    Returns None when no slot fits (caps full for the horizon or campaign ending)."""
    from app.growth.analytics import window_scores

    now = now or datetime.now(timezone.utc)
    cfg = gcfg.get_config(db)
    clip = db.get(Clip, clip_id)
    camp = db.get(Campaign, clip.campaign_id)
    idem = f"{clip_id}:{platform}:package" if mode == "package" else f"{clip_id}:{platform}:{account_id}"
    pub = db.scalar(select(Publication).where(Publication.idempotency_key == idem))
    if pub and pub.status not in ("queued", "scheduled", *INACTIVE):
        return pub  # already in flight or done
    if pub and pub.scheduled_for and pub.status == "scheduled":
        return pub
    explore = should_explore(cfg, f"{clip_id}:{platform}")
    taken = taken_times(db, platform, now, now + timedelta(days=15))
    slot = find_slot(cfg, platform, taken, now, explore=explore, window_scores=window_scores(db, platform),
                     rng=_rng(f"{clip_id}:{platform}"), end_date=camp.end_date if camp else None)
    if slot is None:
        return None
    if pub is None:
        pub = Publication(clip_id=clip_id, platform=platform, social_account_id=account_id if mode != "package" else None,
                          idempotency_key=idem, mode=mode)
        db.add(pub)
    mom = db.get(Moment, clip.moment_id)
    pub.status, pub.error, pub.scheduled_for = "scheduled", None, slot.at
    pub.growth = {**(pub.growth or {}), "window": slot.window, "explore": slot.explore, "timezone": cfg["timezone"],
                  "planned_local": slot.local.strftime("%a %Y-%m-%d %H:%M"),
                  "hook_type": mom.hook_type if mom else None}
    db.flush()
    return pub


def recommended_per_day(db: Session, cfg: dict) -> dict:
    """Configured clips per day, reduced when the queue of ready clips can't sustain it (never filler)."""
    ready = db.scalar(select(func.count()).select_from(Clip).where(Clip.status == "ready",
                                                                   Clip.publication_status.in_(["none", "scheduled"]))) or 0
    out = {}
    for p in gcfg.PLATFORMS:
        want = int(cfg["platforms"][p]["per_day"])
        out[p] = {"configured": want, "ready_clips": int(ready),
                  "days_of_supply": round(ready / want, 1) if want else None,
                  "note": None if ready >= want * 3 else
                  "Fewer than 3 days of ready clips: post fewer rather than lowering the quality bar."}
    return out


def plan(db: Session, now: datetime | None = None, days: int = 7) -> dict:
    """Upcoming free slots and scheduled publications per platform."""
    now = now or datetime.now(timezone.utc)
    cfg = gcfg.get_config(db)
    tz = ZoneInfo(cfg["timezone"])
    end = now + timedelta(days=days)
    out = {"timezone": cfg["timezone"], "platforms": {}, "recommended": recommended_per_day(db, cfg)}
    for p in gcfg.PLATFORMS:
        scheduled = db.execute(select(Publication, Clip, Moment).join(Clip, Clip.id == Publication.clip_id)
                               .join(Moment, Moment.id == Clip.moment_id)
                               .where(Publication.platform == p, Publication.scheduled_for >= now - timedelta(hours=3),
                                      Publication.scheduled_for <= end, Publication.status.not_in(INACTIVE))
                               .order_by(Publication.scheduled_for)).all()
        taken = taken_times(db, p, now, end)
        free = []
        sim = list(taken)
        t = now
        while len(free) < days * max(1, int(cfg["platforms"][p]["per_day"])):
            s = find_slot(cfg, p, sim, t, horizon_days=days + 1)
            if s is None or s.at > end:
                break
            free.append({"at": s.at.isoformat(), "local": s.local.strftime("%a %d %b %H:%M"), "window": s.window})
            sim.append(s.at)
        out["platforms"][p] = {
            "scheduled": [{"publication_id": pub.id, "clip_id": c.id, "title": m.title, "status": pub.status,
                           "mode": pub.mode, "at": pub.scheduled_for.isoformat(),
                           "local": pub.scheduled_for.astimezone(tz).strftime("%a %d %b %H:%M"),
                           "window": (pub.growth or {}).get("window"), "explore": (pub.growth or {}).get("explore", False)}
                          for pub, c, m in scheduled],
            "free_slots": free,
        }
    return out
