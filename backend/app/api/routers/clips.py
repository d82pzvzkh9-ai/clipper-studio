from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.db import get_db
from app.events import audit
from app.jobs.queue import enqueue
from app.models import (Caption, Clip, ClipRender, ComplianceReport, Moment, Publication, QCReport, SocialAccount,
                        SourceVideo)
from app.services.moments import SCORE_KEYS, overall_score

router = APIRouter(prefix="/api", tags=["moments", "clips"])


# ------------------------------------------------------------------ moments


@router.get("/moments")
def list_moments(campaign_id: str | None = None, source_video_id: str | None = None, status: str | None = None,
                 limit: int = 200, db: Session = Depends(get_db)):
    q = select(Moment).order_by(Moment.overall.desc()).limit(min(limit, 1000))
    if campaign_id:
        q = q.where(Moment.campaign_id == campaign_id)
    if source_video_id:
        q = q.where(Moment.source_video_id == source_video_id)
    if status:
        q = q.where(Moment.status == status)
    clips = {c.moment_id: c.id for c in db.scalars(select(Clip))}
    return [ser.moment(m, clip_id=clips.get(m.id)) for m in db.scalars(q)]


class MomentPatch(BaseModel):
    start: float | None = None
    end: float | None = None
    title: str | None = None
    status: str | None = Field(None, pattern="^(candidate|rejected)$")
    scores: dict | None = None


@router.patch("/moments/{mid}")
def patch_moment(mid: str, body: MomentPatch, db: Session = Depends(get_db)):
    from app.services.transcribe import text_in_range
    from app.models import Transcript

    m = db.get(Moment, mid)
    if not m:
        raise HTTPException(404)
    if body.start is not None or body.end is not None:
        s, e = body.start if body.start is not None else m.start, body.end if body.end is not None else m.end
        if e - s < 3:
            raise HTTPException(400, "Moment must be at least 3 seconds")
        m.start, m.end = s, e
        tr = db.scalar(select(Transcript).where(Transcript.source_video_id == m.source_video_id))
        if tr:
            m.transcript = text_in_range(tr.words, s, e)
    if body.title:
        m.title = body.title
    if body.status:
        m.status = body.status
        m.status_reason = "Set by user"
    if body.scores:
        m.scores = {**m.scores, **{k: int(v) for k, v in body.scores.items() if k in SCORE_KEYS}}
        m.overall = overall_score(m.scores)
    m.edited_by_user = True
    audit(db, "moment.edited", "moment", mid, actor="user", campaign_id=m.campaign_id, **body.model_dump(exclude_unset=True))
    db.commit()
    return ser.moment(m)


@router.post("/moments/{mid}/select")
def select_moment(mid: str, db: Session = Depends(get_db)):
    """Manually promote a moment to a clip (bypasses ranking, never bypasses QC/compliance)."""
    m = db.get(Moment, mid)
    if not m:
        raise HTTPException(404)
    existing = db.scalar(select(Clip).where(Clip.moment_id == mid))
    if existing:
        return ser.clip(existing)
    m.status, m.status_reason = "selected", "Selected by user"
    from app.jobs.handlers import hook_title

    hook = hook_title(m.hook)
    c = Clip(campaign_id=m.campaign_id, source_video_id=m.source_video_id, moment_id=m.id, start=m.start, end=m.end,
             edit_plan={"hook_text": hook} if hook else {})
    db.add(c)
    db.flush()
    audit(db, "moment.selected_manual", "moment", mid, actor="user", campaign_id=m.campaign_id)
    enqueue(db, "clip.render", {"clip_id": c.id}, campaign_id=m.campaign_id, idempotency_key=f"render:{c.id}:1")
    db.commit()
    return ser.clip(c)


# ------------------------------------------------------------------ clips


@router.get("/clips")
def list_clips(campaign_id: str | None = None, status: str | None = None, db: Session = Depends(get_db)):
    q = select(Clip).order_by(Clip.created_at.desc())
    if campaign_id:
        q = q.where(Clip.campaign_id == campaign_id)
    if status:
        q = q.where(Clip.status == status)
    out = []
    for c in db.scalars(q):
        m = db.get(Moment, c.moment_id)
        r = db.scalar(select(ClipRender).where(ClipRender.clip_id == c.id, ClipRender.status == "done")
                      .order_by(ClipRender.created_at.desc()))
        out.append(ser.clip(c, title=m.title if m else None, overall=m.overall if m else None,
                            category=m.category if m else None, render=ser.render(r) if r else None))
    return out


@router.get("/clips/{clip_id}")
def get_clip(clip_id: str, db: Session = Depends(get_db)):
    c = db.get(Clip, clip_id)
    if not c:
        raise HTTPException(404)
    m = db.get(Moment, c.moment_id)
    s = db.get(SourceVideo, c.source_video_id)
    renders = db.scalars(select(ClipRender).where(ClipRender.clip_id == clip_id).order_by(ClipRender.created_at.desc())).all()
    qcs = db.scalars(select(QCReport).where(QCReport.clip_id == clip_id).order_by(QCReport.created_at.desc())).all()
    comp = db.scalars(select(ComplianceReport).where(ComplianceReport.clip_id == clip_id)
                      .order_by(ComplianceReport.created_at.desc())).all()
    latest_comp = {}
    for r in comp:
        latest_comp.setdefault(r.platform, r)
    caps = db.scalars(select(Caption).where(Caption.clip_id == clip_id)).all()
    pubs = db.scalars(select(Publication).where(Publication.clip_id == clip_id)).all()
    return ser.clip(c, moment=ser.moment(m) if m else None,
                    source=ser.source(s, storage_key=s.storage_key) if s else None,
                    renders=[ser.render(r) for r in renders], qc=[ser.qc_report(q) for q in qcs],
                    compliance=[ser.compliance(r) for r in latest_comp.values()],
                    captions=[ser.caption(x) for x in caps], publications=[ser.publication(p) for p in pubs])


class ClipEdit(BaseModel):
    start: float | None = None
    end: float | None = None
    layout: str | None = Field(None, pattern="^(track|fit|native)$")
    remove_silence: bool | None = None
    subtitle_corrections: dict[str, str] | None = None
    emphasis: list[str] | None = None
    subtitle_position: float | None = Field(None, ge=0.5, le=0.8)
    uppercase: bool | None = None
    hook_text: str | None = Field(None, max_length=80, description="On-screen hook for the first 3 s; empty string removes it")


@router.post("/clips/{clip_id}/edit")
def edit_clip(clip_id: str, body: ClipEdit, db: Session = Depends(get_db)):
    """Manual correction → re-render → full QC and compliance again."""
    c = db.get(Clip, clip_id)
    if not c:
        raise HTTPException(404)
    plan = dict(c.edit_plan or {})
    rebuild = False
    if body.start is not None or body.end is not None:
        c.start = body.start if body.start is not None else c.start
        c.end = body.end if body.end is not None else c.end
        rebuild = True
    if body.layout:
        plan["layout"], plan["layout_forced"] = body.layout, True
    if body.remove_silence is not None:
        plan["remove_silence"], rebuild = body.remove_silence, True
    for k in ("subtitle_corrections", "emphasis", "subtitle_position", "uppercase", "hook_text"):
        v = getattr(body, k)
        if v is not None:
            plan[k] = v
    plan["version"] = int(plan.get("version", 1)) + 1
    c.edit_plan = plan
    c.status, c.failure_reason, c.compliance_status = "queued", None, "pending"
    c.attempts = 0  # manual edit gets a fresh set of automatic attempts
    audit(db, "clip.edited", "clip", clip_id, actor="user", campaign_id=c.campaign_id, **body.model_dump(exclude_unset=True))
    job = enqueue(db, "clip.render", {"clip_id": clip_id, "rebuild_plan": rebuild}, campaign_id=c.campaign_id,
                  idempotency_key=f"render:{clip_id}:manual:{datetime.now(timezone.utc):%Y%m%d%H%M%S}", priority=50)
    db.commit()
    return {"job_id": job.id, "clip": ser.clip(c)}


class CaptionIn(BaseModel):
    caption: str
    title: str | None = None


@router.put("/clips/{clip_id}/captions/{platform}")
def put_caption(clip_id: str, platform: str, body: CaptionIn, db: Session = Depends(get_db)):
    c = db.get(Clip, clip_id)
    if not c or platform not in {"tiktok", "instagram", "youtube"}:
        raise HTTPException(404)
    row = db.scalar(select(Caption).where(Caption.clip_id == clip_id, Caption.platform == platform))
    if row is None:
        row = Caption(clip_id=clip_id, platform=platform, caption="")
        db.add(row)
    row.caption, row.title, row.edited_by_user = body.caption, body.title, True
    audit(db, "caption.edited", "caption", clip_id, actor="user", campaign_id=c.campaign_id, platform=platform)
    enqueue(db, "clip.compliance", {"clip_id": clip_id}, campaign_id=c.campaign_id,
            idempotency_key=f"compliance:{clip_id}:{datetime.now(timezone.utc):%Y%m%d%H%M%S}")
    db.commit()
    return ser.caption(row)


@router.post("/clips/{clip_id}/compliance")
def recheck(clip_id: str, db: Session = Depends(get_db)):
    c = db.get(Clip, clip_id)
    if not c:
        raise HTTPException(404)
    job = enqueue(db, "clip.compliance", {"clip_id": clip_id}, campaign_id=c.campaign_id,
                  idempotency_key=f"compliance:{clip_id}:{datetime.now(timezone.utc):%Y%m%d%H%M%S}")
    db.commit()
    return {"job_id": job.id}


class PublishIn(BaseModel):
    platform: str = Field(pattern="^(tiktok|instagram|youtube)$")
    account_id: str | None = None
    mode: str = Field("private", pattern="^(direct|private|draft|package)$")
    # now: publish immediately; auto: at the next recommended slot (Growth Engine scheduler)
    when: str = Field("now", pattern="^(now|auto)$")


@router.post("/clips/{clip_id}/publish")
def publish(clip_id: str, body: PublishIn, db: Session = Depends(get_db)):
    c = db.get(Clip, clip_id)
    if not c:
        raise HTTPException(404)
    if c.status != "ready":
        raise HTTPException(409, f"Clip is '{c.status}'; only clips that passed QC can be published.")
    if c.approval_status != "approved":
        # Pressing Publish on a clip is the user's own approval of that clip.
        c.approval_status, c.approved_at = "approved", datetime.now(timezone.utc)
        audit(db, "clip.approved", "clip", clip_id, actor="user", campaign_id=c.campaign_id, via="publish")
    acc = None
    if body.mode != "package":
        acc = db.get(SocialAccount, body.account_id) if body.account_id else None
        if not acc or acc.platform != body.platform:
            raise HTTPException(400, f"Connect a {body.platform} account first (Publishing → Accounts).")
    delay, scheduled_for = 0.0, None
    if body.when == "auto":
        from app.growth.scheduler import reserve

        pub = reserve(db, clip_id, body.platform, mode=body.mode, account_id=acc.id if acc else None)
        if pub is None or pub.scheduled_for is None:
            raise HTTPException(409, f"No free {body.platform} slot in the next two weeks (daily caps or campaign end).")
        scheduled_for = pub.scheduled_for
        if body.mode != "package":
            delay = max(0.0, (scheduled_for - datetime.now(timezone.utc)).total_seconds())
    if body.mode == "package":
        # the package is built now; `scheduled_for` tells the user when to post it
        job = enqueue(db, "publish.package", {"clip_id": clip_id, "platform": body.platform}, campaign_id=c.campaign_id,
                      idempotency_key=f"package:{clip_id}:{body.platform}", requeue_finished=True)
    else:
        job = enqueue(db, "publish.start", {"clip_id": clip_id, "platform": body.platform, "account_id": acc.id,
                                            "mode": body.mode}, campaign_id=c.campaign_id,
                      idempotency_key=f"publish:{clip_id}:{body.platform}:{acc.id}", requeue_finished=True,
                      delay_seconds=delay)
    audit(db, "publish.requested", "clip", clip_id, actor="user", campaign_id=c.campaign_id, **body.model_dump())
    db.commit()
    return {"job_id": job.id, "scheduled_for": scheduled_for.isoformat() if scheduled_for else None}


@router.get("/publications")
def list_publications(campaign_id: str | None = None, db: Session = Depends(get_db)):
    q = select(Publication, Clip).join(Clip, Clip.id == Publication.clip_id).order_by(Publication.created_at.desc())
    if campaign_id:
        q = q.where(Clip.campaign_id == campaign_id)
    out = []
    for p, c in db.execute(q).all():
        m = db.get(Moment, c.moment_id)
        out.append(ser.publication(p, clip_title=m.title if m else None, campaign_id=c.campaign_id))
    return out
