"""Clip Performance Analytics.

One row per published post with its features and metrics at fixed ages (24 h, 72 h, 7 d), so
clips of different ages are compared fairly, plus a growth score normalised within campaign and
platform (docs/growth/SOCIAL_MEDIA_TESTING_PLAN.md, section 3).
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.growth import config as gcfg
from app.models import Clip, MetricSnapshot, Moment, Publication

AGES = {"24h": 24, "72h": 72, "7d": 168}
PRIMARY_AGE = {"tiktok": "72h", "instagram": "72h", "youtube": "7d"}
FIELDS = ("views", "likes", "comments", "shares", "saves", "avg_watch_seconds", "completion_rate")
EXTRA_FIELDS = ("viewed_rate", "avg_view_pct", "reach", "follows", "profile_visits")
MIN_GROUP = 5  # publications per campaign+platform before normalising within the campaign


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _value(s: MetricSnapshot, f: str):
    if f in FIELDS:
        return getattr(s, f)
    return (s.extra or {}).get(f)


def metrics_at(snaps: list[MetricSnapshot], published_at: datetime, hours: float | None) -> dict:
    """Per field, the value from the snapshot closest to `published_at + hours` (±25%).

    `hours=None` gives the latest value per field."""
    out: dict = {}
    for f in FIELDS + EXTRA_FIELDS:
        cands = [s for s in snaps if _value(s, f) is not None]
        if not cands:
            continue
        if hours is None:
            out[f] = _value(max(cands, key=lambda s: _utc(s.captured_at)), f)
            continue
        target = published_at + timedelta(hours=hours)
        tol = timedelta(hours=hours * 0.25)
        near = [s for s in cands if abs(_utc(s.captured_at) - target) <= tol]
        if near:
            out[f] = _value(min(near, key=lambda s: abs(_utc(s.captured_at) - target)), f)
    return out


def duration_bucket(seconds: float) -> str:
    return "short (<30s)" if seconds < 30 else "medium (30-45s)" if seconds < 45 else "long (45s+)"


def derived(m: dict, duration: float) -> dict:
    views = m.get("views")
    ret = m.get("completion_rate")
    if ret is None and m.get("avg_view_pct") is not None:
        ret = float(m["avg_view_pct"]) / 100
    if ret is None and m.get("avg_watch_seconds"):
        ret = min(1.5, float(m["avg_watch_seconds"]) / max(1.0, duration))
    eng = share = None
    if views:
        eng = ((m.get("likes") or 0) + 2 * (m.get("comments") or 0) + 3 * (m.get("shares") or 0)
               + 2 * (m.get("saves") or 0)) / views
        share = (m.get("shares") or 0) / views
    return {"retention": ret, "engagement_rate": eng, "share_rate": share}


def rows(db: Session, *, platform: str | None = None, campaign_id: str | None = None,
         now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    tz = ZoneInfo(gcfg.get_config(db)["timezone"])
    q = (select(Publication, Clip, Moment).join(Clip, Clip.id == Publication.clip_id)
         .join(Moment, Moment.id == Clip.moment_id)
         .where(Publication.status == "published", Publication.published_at.is_not(None)))
    if platform:
        q = q.where(Publication.platform == platform)
    if campaign_id:
        q = q.where(Clip.campaign_id == campaign_id)
    out = []
    for pub, clip, mom in db.execute(q).all():
        snaps = list(db.scalars(select(MetricSnapshot).where(MetricSnapshot.publication_id == pub.id)))
        pa = _utc(pub.published_at)
        local = pa.astimezone(tz)
        dur = max(1.0, clip.end - clip.start)
        age_h = (now - pa).total_seconds() / 3600
        g = pub.growth or {}
        r = {
            "publication_id": pub.id, "clip_id": clip.id, "campaign_id": clip.campaign_id, "platform": pub.platform,
            "title": mom.title, "url": pub.url, "published_at": pa.isoformat(), "age_hours": round(age_h, 1),
            "hook_type": mom.hook_type or "unlabelled", "category": mom.category or "other", "overall": mom.overall,
            "duration": round(dur, 1), "duration_bucket": duration_bucket(dur), "window": gcfg.window_of(local.hour),
            "weekday": gcfg.DAYS[local.weekday()], "local_hour": local.hour, "explore": bool(g.get("explore")),
            "manual": bool(g.get("manual")), "arms": g.get("arms") or {},
            "metrics": {k: metrics_at(snaps, pa, h) for k, h in AGES.items()},
            "latest": metrics_at(snaps, pa, None),
        }
        key = PRIMARY_AGE.get(pub.platform, "72h")
        primary = r["metrics"][key]
        if "views" not in primary and age_h >= AGES[key]:
            # polling started late: fall back to the latest value once the post is old enough
            primary = r["latest"]
        r["primary_age"] = key
        r["primary"] = primary if age_h >= AGES[key] * 0.75 and primary.get("views") is not None else None
        r.update(derived(r["primary"] or r["latest"], dur))
        out.append(r)
    score(out)
    return out


def _z(vals: list[float | None]) -> list[float | None]:
    xs = [v for v in vals if v is not None]
    if len(xs) < 2:
        return [0.0 if v is not None else None for v in vals]
    m, s = float(np.mean(xs)), float(np.std(xs)) or 1.0
    return [(v - m) / s if v is not None else None for v in vals]


def score(rs: list[dict]) -> None:
    """growth_score = 0.5·z(log views) + 0.25·z(retention) + 0.25·z(share rate), within campaign+platform
    (platform-wide when the campaign has fewer than MIN_GROUP posts). Missing parts are dropped."""
    for r in rs:
        r["growth_score"] = None
    scored = [r for r in rs if r["primary"] is not None]
    by_plat: dict[str, list[dict]] = defaultdict(list)
    for r in scored:
        by_plat[r["platform"]].append(r)
    for plat_rows in by_plat.values():
        by_camp: dict[str, list[dict]] = defaultdict(list)
        for r in plat_rows:
            by_camp[r["campaign_id"]].append(r)
        for g in by_camp.values():
            ref = g if len(g) >= MIN_GROUP else plat_rows  # small campaigns: normalise platform-wide
            zs = dict(zip((id(x) for x in ref), _components(ref)))
            for r in g:
                a, b, c = zs[id(r)]
                parts = [(w, v) for w, v in ((0.5, a), (0.25, b), (0.25, c)) if v is not None]
                if parts:
                    r["growth_score"] = round(sum(w * v for w, v in parts) / sum(w for w, _ in parts), 3)


def _components(g: list[dict]) -> list[tuple]:
    zv = _z([math.log10((r["primary"].get("views") or 0) + 1) for r in g])
    zr = _z([r["retention"] for r in g])
    zs = _z([r["share_rate"] for r in g])
    return list(zip(zv, zr, zs))


def groups(rs: list[dict], feature: str, platform: str) -> dict[str, list[float]]:
    out: dict[str, list[float]] = defaultdict(list)
    for r in rs:
        if r["platform"] != platform or r["growth_score"] is None:
            continue
        val = r["arms"].get(feature[4:]) if feature.startswith("arm:") else r.get(feature)
        if val is None:
            continue
        out[str(val)].append(r["growth_score"])
    return dict(out)


def window_scores(db: Session, platform: str) -> dict[str, list[float]]:
    return groups(rows(db, platform=platform), "window", platform)


def platform_comparison(rs: list[dict]) -> list[dict]:
    out = []
    for p in gcfg.PLATFORMS:
        pr = [r for r in rs if r["platform"] == p]
        prim = [r for r in pr if r["primary"]]

        def med(vals):
            vals = [v for v in vals if v is not None]
            return round(float(median(vals)), 4) if vals else None

        out.append({"platform": p, "posts": len(pr), "measured": len(prim), "primary_age": PRIMARY_AGE[p],
                    "median_views": med([r["primary"].get("views") for r in prim]),
                    "median_retention": med([r["retention"] for r in prim]),
                    "median_share_rate": med([r["share_rate"] for r in prim]),
                    "median_engagement_rate": med([r["engagement_rate"] for r in prim]),
                    "median_viewed_rate": med([r["primary"].get("viewed_rate") for r in prim])})
    return out


def cross_platform(rs: list[dict]) -> list[dict]:
    """The same clip on several platforms, side by side (latest views)."""
    by_clip: dict[str, dict] = {}
    for r in rs:
        e = by_clip.setdefault(r["clip_id"], {"clip_id": r["clip_id"], "title": r["title"], "platforms": {}})
        e["platforms"][r["platform"]] = {"views": r["latest"].get("views"), "growth_score": r["growth_score"]}
    return [e for e in by_clip.values() if len(e["platforms"]) >= 2]
