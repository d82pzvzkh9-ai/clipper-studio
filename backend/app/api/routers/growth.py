"""Social Media Growth Engine API: settings, schedule, manual posts/metrics, analytics, insights, decisions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.db import get_db
from app.events import audit
from app.growth import analyst, optimizer
from app.growth import analytics as an
from app.growth import config as gcfg
from app.growth import scheduler as sched
from app.growth.hooks import HOOKS
from app.models import Clip, GrowthDecision, MetricSnapshot, Publication, SocialAccount

router = APIRouter(prefix="/api/growth", tags=["growth"])


@router.get("/config")
def get_config(db: Session = Depends(get_db)):
    return {"config": gcfg.get_config(db), "windows": gcfg.WINDOWS, "hooks": HOOKS}


@router.put("/config")
def put_config(patch: dict, db: Session = Depends(get_db)):
    try:
        cfg = gcfg.save_config(db, patch)
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(422, str(e)) from e
    audit(db, "growth.config_updated", "settings", gcfg.KEY, actor="user")
    db.commit()
    return {"config": cfg}


@router.get("/schedule")
def schedule(days: int = 7, db: Session = Depends(get_db)):
    return sched.plan(db, days=max(1, min(days, 14)))


class Reschedule(BaseModel):
    scheduled_for: datetime | None = None  # None = next free slot


@router.post("/publications/{pid}/reschedule")
def reschedule(pid: str, body: Reschedule, db: Session = Depends(get_db)):
    pub = db.get(Publication, pid)
    if not pub:
        raise HTTPException(404)
    if pub.status not in ("scheduled", "package_ready", "queued"):
        raise HTTPException(409, f"Publication is '{pub.status}' and can no longer be moved.")
    if body.scheduled_for:
        at = body.scheduled_for if body.scheduled_for.tzinfo else body.scheduled_for.replace(tzinfo=timezone.utc)
        pub.scheduled_for = at.astimezone(timezone.utc)
        pub.growth = {**(pub.growth or {}), "explore": False, "manual_time": True}
    else:
        pub.scheduled_for = None
        cfg = gcfg.get_config(db)
        now = datetime.now(timezone.utc)
        taken = sched.taken_times(db, pub.platform, now, now + timedelta(days=15))
        slot = sched.find_slot(cfg, pub.platform, taken, now)
        if not slot:
            raise HTTPException(409, "No free slot in the next two weeks.")
        pub.scheduled_for = slot.at
        pub.growth = {**(pub.growth or {}), "window": slot.window, "explore": False}
    audit(db, "growth.rescheduled", "publication", pid, actor="user", at=pub.scheduled_for.isoformat())
    db.commit()
    return ser.publication(pub)


class Posted(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    posted_at: datetime | None = None
    external_id: str | None = None


@router.post("/publications/{pid}/posted")
def mark_posted(pid: str, body: Posted, db: Session = Depends(get_db)):
    """Register a manually posted clip (package mode) so it enters analytics and metrics polling."""
    pub = db.get(Publication, pid)
    if not pub:
        raise HTTPException(404)
    if pub.status not in ("package_ready", "scheduled", "draft_ready"):
        raise HTTPException(409, f"Publication is '{pub.status}'.")
    if not body.url.startswith("https://"):
        raise HTTPException(422, "Use the https link of the post.")
    at = body.posted_at or datetime.now(timezone.utc)
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    pub.status, pub.url, pub.published_at = "published", body.url, at.astimezone(timezone.utc)
    pub.external_id = body.external_id or external_id_from_url(pub.platform, body.url)
    if pub.social_account_id is None:
        acc = db.scalar(select(SocialAccount).where(SocialAccount.platform == pub.platform,
                                                    SocialAccount.status == "active"))
        pub.social_account_id = acc.id if acc else None
    pub.growth = {**(pub.growth or {}), "manual": True}
    clip = db.get(Clip, pub.clip_id)
    clip.publication_status = "published"
    audit(db, "publication.marked_posted", "publication", pid, actor="user", url=body.url)
    db.commit()
    return ser.publication(pub)


def external_id_from_url(platform: str, url: str) -> str | None:
    import re

    pats = {"tiktok": r"/video/(\d+)", "youtube": r"(?:shorts/|v=|youtu\.be/)([\w-]{6,})", "instagram": r"/reels?/([\w-]+)"}
    m = re.search(pats.get(platform, r"$^"), url)
    return m.group(1) if m else None


class ManualMetrics(BaseModel):
    measured_at: datetime | None = None
    views: int | None = Field(None, ge=0)
    likes: int | None = Field(None, ge=0)
    comments: int | None = Field(None, ge=0)
    shares: int | None = Field(None, ge=0)
    saves: int | None = Field(None, ge=0)
    avg_watch_seconds: float | None = Field(None, ge=0)
    completion_rate: float | None = Field(None, ge=0, le=1)
    viewed_rate: float | None = Field(None, ge=0, le=1, description="YouTube: viewed vs swiped away")
    avg_view_pct: float | None = Field(None, ge=0, le=500)
    reach: int | None = Field(None, ge=0)
    follows: int | None = Field(None, ge=0)
    profile_visits: int | None = Field(None, ge=0)


@router.post("/publications/{pid}/metrics")
def add_metrics(pid: str, body: ManualMetrics, db: Session = Depends(get_db)):
    pub = db.get(Publication, pid)
    if not pub:
        raise HTTPException(404)
    if pub.status != "published":
        raise HTTPException(409, "Only published posts have metrics.")
    d = body.model_dump()
    extra = {k: d.pop(k) for k in an.EXTRA_FIELDS if d.get(k) is not None}
    for k in an.EXTRA_FIELDS:
        d.pop(k, None)
    at = d.pop("measured_at") or datetime.now(timezone.utc)
    if all(v is None for v in d.values()) and not extra:
        raise HTTPException(422, "Enter at least one metric.")
    snap = MetricSnapshot(publication_id=pid, captured_at=at if at.tzinfo else at.replace(tzinfo=timezone.utc),
                          source="manual", extra=extra, **d)
    db.add(snap)
    audit(db, "growth.manual_metrics", "publication", pid, actor="user")
    db.commit()
    return {"id": snap.id}


@router.get("/analytics")
def analytics(platform: str | None = None, campaign_id: str | None = None, db: Session = Depends(get_db)):
    rs = an.rows(db, platform=platform, campaign_id=campaign_id)
    return {"rows": sorted(rs, key=lambda r: r["published_at"], reverse=True),
            "platforms": an.platform_comparison(rs), "cross_platform": an.cross_platform(rs)}


@router.get("/insights")
def insights(db: Session = Depends(get_db)):
    return {"report": analyst.latest(db), "priors": optimizer.get_priors(db)}


@router.post("/analyze")
def analyze(use_ai: bool = False, db: Session = Depends(get_db)):
    res = optimizer.run(db, use_ai=use_ai)
    db.commit()
    return {**res, "report": analyst.latest(db), "priors": optimizer.get_priors(db)}


def _decision(d: GrowthDecision) -> dict:
    return {"id": d.id, "kind": d.kind, "platform": d.platform, "status": d.status, "summary": d.summary,
            "change": d.change, "evidence": d.evidence, "created_at": d.created_at.isoformat()}


@router.get("/decisions")
def decisions(db: Session = Depends(get_db)):
    return [_decision(d) for d in db.scalars(select(GrowthDecision).order_by(GrowthDecision.created_at.desc()).limit(100))]


@router.post("/decisions/{did}/apply")
def apply_decision(did: str, db: Session = Depends(get_db)):
    d = db.get(GrowthDecision, did)
    if not d:
        raise HTTPException(404)
    try:
        optimizer.apply(db, d)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    audit(db, "growth.decision_applied", "growth_decision", did, actor="user")
    db.commit()
    return _decision(d)


@router.post("/decisions/{did}/reject")
def reject_decision(did: str, db: Session = Depends(get_db)):
    d = db.get(GrowthDecision, did)
    if not d:
        raise HTTPException(404)
    if d.status != "proposed":
        raise HTTPException(409, f"decision is already {d.status}")
    d.status = "rejected"
    audit(db, "growth.decision_rejected", "growth_decision", did, actor="user")
    db.commit()
    return _decision(d)
