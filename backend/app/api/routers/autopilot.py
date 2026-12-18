"""Autopilot: approval queue, Clip Army submissions, status."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.autopilot import core
from app.autopilot import telegram as tg
from app.config import get_settings
from app.db import get_db
from app.models import Caption, Clip, ClipRender, Moment, Publication

router = APIRouter(prefix="/api", tags=["autopilot"])


def _clip_card(db: Session, c: Clip) -> dict:
    m = db.get(Moment, c.moment_id)
    r = db.scalar(select(ClipRender).where(ClipRender.clip_id == c.id, ClipRender.status == "done")
                  .order_by(ClipRender.created_at.desc()))
    pubs = db.scalars(select(Publication).where(Publication.clip_id == c.id).order_by(Publication.scheduled_for))
    caps = {x.platform: {"title": x.title, "caption": x.caption}
            for x in db.scalars(select(Caption).where(Caption.clip_id == c.id))}
    return ser.clip(c, title=m.title if m else None, overall=m.overall if m else None, hook=m.hook if m else None,
                    render_key=r.storage_key if r else None, thumbnail_key=r.thumbnail_key if r else None,
                    publications=[ser.publication(p) for p in pubs], captions=caps)


@router.get("/autopilot/approvals")
def approvals(db: Session = Depends(get_db)):
    """Ready clips waiting for the user's yes/no, soonest slot first."""
    ids = list(db.scalars(select(Publication.clip_id).where(Publication.status.in_(("awaiting_approval", "expired")))
                          .distinct()))
    clips = [c for c in (db.get(Clip, i) for i in ids) if c and c.approval_status == "pending" and c.status == "ready"]
    cards = [_clip_card(db, c) for c in clips]
    cards.sort(key=lambda x: min([p["scheduled_for"] or "9" for p in x["publications"]] or ["9"]))
    return cards


@router.post("/clips/{clip_id}/approve")
def approve(clip_id: str, db: Session = Depends(get_db)):
    try:
        pubs = core.approve(db, clip_id, actor="user")
    except LookupError as e:
        raise HTTPException(404) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    db.commit()
    return {"planned": [ser.publication(p) for p in pubs]}


class RejectIn(BaseModel):
    note: str | None = Field(None, max_length=500)


@router.post("/clips/{clip_id}/reject")
def reject(clip_id: str, body: RejectIn | None = None, db: Session = Depends(get_db)):
    try:
        n = core.reject(db, clip_id, actor="user", note=body.note if body else None)
    except LookupError as e:
        raise HTTPException(404) from e
    db.commit()
    return {"cancelled": n}


@router.get("/autopilot/submissions")
def submissions(db: Session = Depends(get_db)):
    """Live posts with their Clip Army deadline, and hand-offs still waiting for the user's post link."""
    live = db.scalars(select(Publication).where(Publication.status == "published",
                                                Publication.submission_deadline.is_not(None))
                      .order_by(Publication.submitted_at.is_not(None), Publication.submission_deadline.desc()).limit(100))
    waiting = db.scalars(select(Publication).where(Publication.status.in_(("draft_ready", "package_ready")))
                         .order_by(Publication.scheduled_for))

    def title(p: Publication) -> str | None:
        c = db.get(Clip, p.clip_id)
        m = db.get(Moment, c.moment_id) if c else None
        return m.title if m else None

    return {"live": [ser.publication(p, clip_title=title(p)) for p in live],
            "needs_link": [ser.publication(p, clip_title=title(p)) for p in waiting],
            "cliparmy_url": get_settings().cliparmy_url}


@router.post("/publications/{pid}/submitted")
def submitted(pid: str, db: Session = Depends(get_db)):
    try:
        pub = core.mark_submitted(db, pid, actor="user")
    except LookupError as e:
        raise HTTPException(404) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    db.commit()
    return ser.publication(pub)


@router.get("/autopilot/status")
def status(db: Session = Depends(get_db)):
    return {"telegram": tg.configured(), "default_modes": core.DEFAULT_MODES, "supply": core.supply(db),
            "cliparmy_url": get_settings().cliparmy_url}
