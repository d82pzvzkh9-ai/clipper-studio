from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.config import get_settings
from app.db import get_db
from app.events import audit
from app.jobs.queue import enqueue
from app.models import Campaign, Clip, CostEntry, Moment, Publication, RuleSource, Rulebook, SourceVideo
from app.services.rulebook import (FIELD_NAMES, RuleField, RulebookData, content_hash, latest_rulebook, save_rulebook,
                                   validate_rulebook)

router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])


class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    clip_army_campaign_id: str | None = None
    brand: str | None = None
    description: str | None = None
    budget_usd: float | None = None
    settings: dict | None = None


class CampaignPatch(BaseModel):
    name: str | None = None
    clip_army_campaign_id: str | None = None
    brand: str | None = None
    description: str | None = None
    budget_usd: float | None = None
    settings: dict | None = None
    start_date: date | None = None
    end_date: date | None = None


# auto_publish = autopilot: finished clips are planned into the schedule and wait for the user's approval per clip.
DEFAULT_SETTINGS = {"clips_per_source": 5, "max_clips": 20, "min_overall": 6.5, "auto_publish": True,
                    "publish_modes": {"tiktok": "draft", "instagram": "direct", "youtube": "package"},
                    "platforms": [], "accounts": {}, "retention_days_after_end": 7}


def _get(db: Session, cid: str) -> Campaign:
    c = db.get(Campaign, cid)
    if not c:
        raise HTTPException(404, "Campaign not found")
    return c


def _stats(db: Session, cid: str) -> dict:
    count = lambda model, *w: db.scalar(select(func.count()).select_from(model).where(*w)) or 0  # noqa: E731
    return {
        "sources": count(SourceVideo, SourceVideo.campaign_id == cid, SourceVideo.deleted_at.is_(None)),
        "sources_analyzed": count(SourceVideo, SourceVideo.campaign_id == cid, SourceVideo.status == "analyzed"),
        "moments": count(Moment, Moment.campaign_id == cid),
        "clips": count(Clip, Clip.campaign_id == cid),
        "clips_ready": count(Clip, Clip.campaign_id == cid, Clip.status == "ready"),
        "clips_failed": count(Clip, Clip.campaign_id == cid, Clip.status == "failed"),
        "published": db.scalar(select(func.count()).select_from(Publication).join(Clip, Clip.id == Publication.clip_id)
                               .where(Clip.campaign_id == cid, Publication.status == "published")) or 0,
        "cost_usd": round(db.scalar(select(func.coalesce(func.sum(CostEntry.cost_usd), 0)).where(CostEntry.campaign_id == cid)) or 0, 4),
    }


@router.get("")
def list_campaigns(db: Session = Depends(get_db)):
    rows = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    out = []
    for c in rows:
        rb = latest_rulebook(db, c.id)
        out.append(ser.campaign(c, stats=_stats(db, c.id), rulebook_status=rb.status if rb else None,
                                rulebook=ser.rulebook(rb) if rb else None))
    return out


@router.post("", status_code=201)
def create_campaign(body: CampaignIn, db: Session = Depends(get_db)):
    c = Campaign(name=body.name, clip_army_campaign_id=body.clip_army_campaign_id, brand=body.brand,
                 description=body.description, budget_usd=body.budget_usd or get_settings().default_campaign_budget_usd,
                 settings={**DEFAULT_SETTINGS, **(body.settings or {})})
    db.add(c)
    db.flush()
    audit(db, "campaign.created", "campaign", c.id, actor="user", campaign_id=c.id)
    db.commit()
    return ser.campaign(c)


@router.get("/{cid}")
def get_campaign(cid: str, db: Session = Depends(get_db)):
    c = _get(db, cid)
    rb = latest_rulebook(db, cid)
    return ser.campaign(c, stats=_stats(db, cid), rulebook=ser.rulebook(rb) if rb else None)


@router.patch("/{cid}")
def patch_campaign(cid: str, body: CampaignPatch, db: Session = Depends(get_db)):
    c = _get(db, cid)
    data = body.model_dump(exclude_unset=True)
    if "settings" in data:
        c.settings = {**(c.settings or {}), **data.pop("settings")}
    for k, v in data.items():
        setattr(c, k, v)
    audit(db, "campaign.updated", "campaign", cid, actor="user", campaign_id=cid, fields=list(body.model_dump(exclude_unset=True)))
    db.commit()
    return ser.campaign(c)


@router.delete("/{cid}", status_code=204)
def delete_campaign(cid: str, db: Session = Depends(get_db)):
    from app.storage import get_storage

    c = _get(db, cid)
    get_storage().delete_prefix(f"campaigns/{cid}")
    audit(db, "campaign.deleted", "campaign", cid, actor="user", campaign_id=cid, name=c.name)
    db.delete(c)
    db.commit()


# ------------------------------------------------------------------ lifecycle


@router.post("/{cid}/start")
def start(cid: str, db: Session = Depends(get_db)):
    c = _get(db, cid)
    rb = latest_rulebook(db, cid)
    if rb is None:
        raise HTTPException(409, "Add the campaign briefing and extract the rulebook first.")
    if rb.status == "blocked":
        raise HTTPException(409, "Rulebook is blocked: " + "; ".join(i["message"] for i in rb.issues if i["severity"] == "blocking"))
    c.status, c.status_reason = "running", None
    job = enqueue(db, "campaign.start", {"campaign_id": cid}, campaign_id=cid,
                  idempotency_key=f"start:{cid}:{datetime.now(timezone.utc):%Y%m%d%H%M%S}", priority=10)
    db.commit()
    return {"job_id": job.id, "campaign": ser.campaign(c)}


@router.post("/{cid}/pause")
def pause(cid: str, db: Session = Depends(get_db)):
    c = _get(db, cid)
    c.status, c.status_reason = "paused", "Paused by user"
    audit(db, "campaign.paused", "campaign", cid, actor="user", campaign_id=cid)
    db.commit()
    return ser.campaign(c)


@router.post("/{cid}/resume")
def resume(cid: str, db: Session = Depends(get_db)):
    from app.jobs.queue import retry_job
    from app.models import Job

    c = _get(db, cid)
    rb = latest_rulebook(db, cid)
    if not rb or rb.status == "blocked":
        raise HTTPException(409, "Resolve the rulebook issues first.")
    c.status, c.status_reason = "running", None
    for j in db.scalars(select(Job).where(Job.campaign_id == cid, Job.status == "blocked")):
        retry_job(db, j)
    audit(db, "campaign.resumed", "campaign", cid, actor="user", campaign_id=cid)
    db.commit()
    return ser.campaign(c)


@router.post("/{cid}/end")
def end(cid: str, db: Session = Depends(get_db)):
    c = _get(db, cid)
    c.status, c.status_reason = "ended", "Ended by user"
    c.end_date = c.end_date or datetime.now(timezone.utc).date()
    audit(db, "campaign.ended", "campaign", cid, actor="user", campaign_id=cid)
    db.commit()
    return ser.campaign(c)


class JoinIn(BaseModel):
    joined_at: datetime | None = None


@router.post("/{cid}/joined")
def mark_joined(cid: str, body: JoinIn, db: Session = Depends(get_db)):
    """User confirms they joined this campaign on cliparmy.nl (clips only count if posted afterwards)."""
    c = _get(db, cid)
    c.joined_at = body.joined_at or datetime.now(timezone.utc)
    audit(db, "campaign.joined", "campaign", cid, actor="user", campaign_id=cid)
    db.commit()
    return ser.campaign(c)


# ------------------------------------------------------------------ rules


class RuleSourceIn(BaseModel):
    kind: str = Field("briefing", pattern="^(briefing|url|note|file)$")
    title: str = "Campaign briefing"
    content: str | None = None
    url: str | None = None


@router.get("/{cid}/rule-sources")
def list_rule_sources(cid: str, db: Session = Depends(get_db)):
    _get(db, cid)
    rows = db.scalars(select(RuleSource).where((RuleSource.campaign_id == cid) | RuleSource.campaign_id.is_(None))
                      .order_by(RuleSource.created_at)).all()
    return [ser.rule_source(r) for r in rows]


@router.post("/{cid}/rule-sources", status_code=201)
def add_rule_source(cid: str, body: RuleSourceIn, db: Session = Depends(get_db)):
    import httpx

    _get(db, cid)
    content = (body.content or "").strip()
    if body.url and not content:
        try:
            r = httpx.get(body.url, timeout=30, follow_redirects=True)
            r.raise_for_status()
            content = r.text[:200_000]
        except httpx.HTTPError as e:
            raise HTTPException(400, f"Could not fetch URL ({e}). Paste the text instead.")
        if len(content) < 300 or "<div id=\"root\"></div>" in content:
            raise HTTPException(400, "This page needs a browser/login to show its content. Copy the briefing text and paste it instead.")
    if not content:
        raise HTTPException(400, "Provide the briefing text or a URL.")
    s = RuleSource(campaign_id=cid, kind=body.kind, title=body.title, url=body.url, content=content,
                   content_hash=content_hash(content))
    db.add(s)
    db.flush()
    audit(db, "rule_source.added", "rule_source", s.id, actor="user", campaign_id=cid, title=body.title)
    job = enqueue(db, "campaign.extract_rules", {"campaign_id": cid}, campaign_id=cid,
                  idempotency_key=f"rules:{cid}:{s.id}", priority=20)
    db.commit()
    return {"source": ser.rule_source(s), "job_id": job.id}


@router.delete("/{cid}/rule-sources/{sid}", status_code=204)
def delete_rule_source(cid: str, sid: str, db: Session = Depends(get_db)):
    s = db.get(RuleSource, sid)
    if not s or s.campaign_id != cid:
        raise HTTPException(404)
    db.delete(s)
    audit(db, "rule_source.deleted", "rule_source", sid, actor="user", campaign_id=cid)
    db.commit()


@router.post("/{cid}/rules/extract")
def re_extract(cid: str, db: Session = Depends(get_db)):
    _get(db, cid)
    job = enqueue(db, "campaign.extract_rules", {"campaign_id": cid}, campaign_id=cid,
                  idempotency_key=f"rules:{cid}:{datetime.now(timezone.utc):%Y%m%d%H%M%S}", priority=20)
    db.commit()
    return {"job_id": job.id}


@router.get("/{cid}/rulebooks")
def list_rulebooks(cid: str, db: Session = Depends(get_db)):
    rows = db.scalars(select(Rulebook).where(Rulebook.campaign_id == cid).order_by(Rulebook.version.desc())).all()
    return [ser.rulebook(r) for r in rows]


class RulebookEdit(BaseModel):
    changes: dict = Field(description="field -> new value")
    confirm_fields: list[str] = Field(default_factory=list, description="fields the user confirms as correct (e.g. 'no hashtags required')")


@router.put("/{cid}/rulebook")
def edit_rulebook(cid: str, body: RulebookEdit, db: Session = Depends(get_db)):
    """Manual correction: creates a new rulebook version marked as user-confirmed for the edited fields."""
    c = _get(db, cid)
    prev = latest_rulebook(db, cid)
    data = RulebookData(**(prev.data if prev else {}))
    unknown = [k for k in body.changes if k not in FIELD_NAMES and k != "ai_editing_notes"]
    if unknown:
        raise HTTPException(400, f"Unknown fields: {unknown}")
    merged = data.model_dump()
    merged.update(body.changes)
    try:
        new = RulebookData(**merged)
    except Exception as e:
        raise HTTPException(400, str(e))
    for k in list(body.changes) + body.confirm_fields:
        if k in FIELD_NAMES:
            new.fields[k] = RuleField(status="stated", evidence="Confirmed by user in Clipper Studio", note="set by user")
    row = save_rulebook(db, c, new, created_by="user", source_ids=prev.source_ids if prev else [], confirmed=True)
    audit(db, "rulebook.edited", "rulebook", row.id, actor="user", campaign_id=cid, fields=list(body.changes) + body.confirm_fields)
    db.commit()
    return ser.rulebook(row)


@router.get("/{cid}/rulebook/validate")
def validate(cid: str, db: Session = Depends(get_db)):
    rb = latest_rulebook(db, cid)
    if not rb:
        raise HTTPException(404, "No rulebook")
    return [i.model_dump() for i in validate_rulebook(RulebookData(**rb.data))]
