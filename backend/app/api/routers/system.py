"""Overview, analytics, jobs, notifications, settings, media, OAuth."""

from __future__ import annotations

import mimetypes
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.config import get_settings
from app.db import get_db
from app.events import audit
from app.jobs.queue import cancel_job, retry_job
from app.models import (Campaign, Clip, CostEntry, Job, LogEntry, MetricSnapshot, Moment, Notification, OAuthState,
                        Publication, SocialAccount, SourceVideo, AuditLog)
from app.storage import get_storage, sign_media

router = APIRouter(prefix="/api", tags=["system"])
public = APIRouter(prefix="/api", tags=["public"])


@public.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"ok": True, "environment": get_settings().environment}


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    cnt = lambda model, *w: db.scalar(select(func.count()).select_from(model).where(*w)) or 0  # noqa: E731
    latest = _latest_metrics(db)
    return {
        "active_campaigns": cnt(Campaign, Campaign.status == "running"),
        "campaigns": cnt(Campaign),
        "source_videos": cnt(SourceVideo, SourceVideo.deleted_at.is_(None)),
        "videos_analyzed": cnt(SourceVideo, SourceVideo.status == "analyzed"),
        "moments_detected": cnt(Moment),
        "clips_generated": cnt(Clip, Clip.status.in_(["ready", "published"])),
        "clips_in_progress": cnt(Clip, Clip.status.in_(["queued", "rendering", "qc"])),
        "clips_failed": cnt(Clip, Clip.status == "failed"),
        "clips_published": cnt(Publication, Publication.status == "published"),
        "failed_tasks": cnt(Job, Job.status.in_(["dead", "blocked"])),
        "running_tasks": cnt(Job, Job.status == "running"),
        "queued_tasks": cnt(Job, Job.status.in_(["queued", "failed"])),
        "views": sum(m["views"] or 0 for m in latest) if latest else None,
        "likes": sum(m["likes"] or 0 for m in latest) if latest else None,
        "cost_usd_30d": round(db.scalar(select(func.coalesce(func.sum(CostEntry.cost_usd), 0)).where(
            CostEntry.created_at >= datetime.now(timezone.utc) - timedelta(days=30))) or 0, 2),
        "unread_notifications": cnt(Notification, Notification.read.is_(False)),
    }


def _latest_metrics(db: Session) -> list[dict]:
    sub = select(MetricSnapshot.publication_id, func.max(MetricSnapshot.captured_at).label("m")).group_by(
        MetricSnapshot.publication_id).subquery()
    rows = db.execute(select(MetricSnapshot).join(sub, (sub.c.publication_id == MetricSnapshot.publication_id) &
                                                  (sub.c.m == MetricSnapshot.captured_at))).scalars().all()
    return [{"publication_id": r.publication_id, "views": r.views, "likes": r.likes, "comments": r.comments,
             "shares": r.shares, "saves": r.saves, "avg_watch_seconds": r.avg_watch_seconds,
             "completion_rate": r.completion_rate, "captured_at": r.captured_at.isoformat()} for r in rows]


@router.get("/analytics")
def analytics(campaign_id: str | None = None, db: Session = Depends(get_db)):
    from app.services.learning import get_learning, latest_metrics, performance_index

    rows = latest_metrics(db, campaign_id)
    perf = performance_index(rows) if rows else []
    by_platform: dict[str, dict] = defaultdict(lambda: {"clips": 0, "views": 0, "likes": 0, "comments": 0, "shares": 0})
    by_category: dict[str, dict] = defaultdict(lambda: {"clips": 0, "views": 0, "perf": 0.0, "eng": 0.0})
    for r, p in zip(rows, perf):
        bp = by_platform[r["platform"]]
        bp["clips"] += 1
        for k in ("views", "likes", "comments", "shares"):
            bp[k] += r[k] or 0
        bc = by_category[r["category"] or "other"]
        bc["clips"] += 1
        bc["views"] += r["views"] or 0
        bc["perf"] += p
        bc["eng"] += r["engagement_rate"]
    cats = [{"category": k, "clips": v["clips"], "views": v["views"], "avg_performance": round(v["perf"] / v["clips"], 2),
             "avg_engagement_rate": round(v["eng"] / v["clips"], 4)} for k, v in by_category.items()]
    top = sorted(zip(rows, perf), key=lambda x: -x[1])[:10]
    pubs_q = select(Publication.status, func.count()).group_by(Publication.status)
    cost_q = select(CostEntry.purpose, func.sum(CostEntry.cost_usd)).group_by(CostEntry.purpose)
    if campaign_id:
        cost_q = cost_q.where(CostEntry.campaign_id == campaign_id)
    return {
        "clips_with_metrics": len(rows),
        "by_platform": [{"platform": k, **v} for k, v in by_platform.items()],
        "by_category": sorted(cats, key=lambda c: -c["avg_performance"]),
        "top_clips": [{**{k: r[k] for k in ("clip_id", "platform", "category", "views", "likes", "comments", "shares",
                                             "engagement_rate", "retention", "overall")}, "performance": round(p, 2)}
                      for r, p in top],
        "score_vs_performance": [{"overall": r["overall"], "performance": round(p, 3), "platform": r["platform"]}
                                 for r, p in zip(rows, perf)],
        "learning": get_learning(db, campaign_id),
        "publication_status": dict(db.execute(pubs_q).all()),
        "costs_by_purpose": {k: round(v or 0, 4) for k, v in db.execute(cost_q).all()},
    }


# ------------------------------------------------------------------ jobs / logs


@router.get("/jobs")
def list_jobs(status: str | None = None, campaign_id: str | None = None, limit: int = 100, db: Session = Depends(get_db)):
    q = select(Job).order_by(Job.updated_at.desc()).limit(min(limit, 500))
    if status:
        q = q.where(Job.status.in_(status.split(",")))
    if campaign_id:
        q = q.where(Job.campaign_id == campaign_id)
    return [ser.job(j) for j in db.scalars(q)]


@router.get("/jobs/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if not j:
        raise HTTPException(404)
    logs = db.scalars(select(LogEntry).where(LogEntry.job_id == job_id).order_by(LogEntry.created_at)).all()
    return {**ser.job(j), "logs": [{"at": lg.created_at.isoformat(), "level": lg.level, "message": lg.message} for lg in logs]}


@router.post("/jobs/{job_id}/retry")
def retry(job_id: str, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if not j:
        raise HTTPException(404)
    if j.status == "running":
        raise HTTPException(409, "Job is running")
    retry_job(db, j)
    audit(db, "job.retried", "job", job_id, actor="user", campaign_id=j.campaign_id)
    db.commit()
    return ser.job(j)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if not j:
        raise HTTPException(404)
    cancel_job(db, j)
    audit(db, "job.cancelled", "job", job_id, actor="user", campaign_id=j.campaign_id)
    db.commit()
    return ser.job(j)


@router.get("/logs")
def logs(campaign_id: str | None = None, level: str | None = None, limit: int = 200, db: Session = Depends(get_db)):
    q = select(LogEntry).order_by(LogEntry.created_at.desc()).limit(min(limit, 1000))
    if campaign_id:
        q = q.where(LogEntry.campaign_id == campaign_id)
    if level:
        q = q.where(LogEntry.level == level)
    return [{"at": lg.created_at.isoformat(), "level": lg.level, "message": lg.message, "job_id": lg.job_id,
             "campaign_id": lg.campaign_id} for lg in db.scalars(q)]


@router.get("/audit")
def audit_log(campaign_id: str | None = None, entity_id: str | None = None, limit: int = 200, db: Session = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 1000))
    if campaign_id:
        q = q.where(AuditLog.campaign_id == campaign_id)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    return [{"at": a.created_at.isoformat(), "actor": a.actor, "action": a.action, "entity_type": a.entity_type,
             "entity_id": a.entity_id, "data": a.data} for a in db.scalars(q)]


@router.get("/notifications")
def notifications(unread: bool = False, db: Session = Depends(get_db)):
    q = select(Notification).order_by(Notification.created_at.desc()).limit(100)
    if unread:
        q = q.where(Notification.read.is_(False))
    return [{"id": n.id, "at": n.created_at.isoformat(), "level": n.level, "title": n.title, "body": n.body,
             "campaign_id": n.campaign_id, "link": n.link, "read": n.read} for n in db.scalars(q)]


@router.post("/notifications/read")
def mark_read(db: Session = Depends(get_db)):
    for n in db.scalars(select(Notification).where(Notification.read.is_(False))):
        n.read = True
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ settings / integrations


@router.get("/settings")
def settings_status():
    from app.publish.registry import PUBLISHERS

    s = get_settings()
    return {
        "environment": s.environment,
        "ai": {"anthropic_configured": bool(s.anthropic_api_key), "model": s.claude_model, "fast_model": s.claude_fast_model},
        "transcription": {"provider": s.transcription_provider, "openai_configured": bool(s.openai_api_key),
                          "local_model": s.local_whisper_model},
        "storage": {"backend": s.storage_backend},
        "encryption_configured": bool(s.encryption_key),
        "auth_enabled": bool(s.admin_token),
        "notify_webhook_configured": bool(s.notify_webhook_url),
        "default_campaign_budget_usd": s.default_campaign_budget_usd,
        "platforms": {k: {"configured": p.configured(), "setup": p.setup_help(), "scopes": p.scopes}
                      for k, p in PUBLISHERS.items()},
    }


@router.get("/accounts")
def accounts(db: Session = Depends(get_db)):
    return [ser.account(a) for a in db.scalars(select(SocialAccount).order_by(SocialAccount.created_at))]


@router.delete("/accounts/{aid}", status_code=204)
def disconnect(aid: str, db: Session = Depends(get_db)):
    a = db.get(SocialAccount, aid)
    if not a:
        raise HTTPException(404)
    audit(db, "account.disconnected", "social_account", aid, actor="user", platform=a.platform)
    db.delete(a)
    db.commit()


@router.get("/oauth/{platform}/start")
def oauth_start(platform: str, db: Session = Depends(get_db)):
    from app.publish.base import NotConfigured, pkce_pair
    from app.publish.registry import PUBLISHERS

    if platform not in PUBLISHERS:
        raise HTTPException(404)
    state = secrets.token_urlsafe(24)
    verifier, challenge = pkce_pair()
    use_pkce = platform in {"tiktok", "youtube"}
    db.add(OAuthState(state=state, platform=platform, code_verifier=verifier if use_pkce else None))
    db.commit()
    try:
        url = PUBLISHERS[platform].authorize_url(state, challenge if use_pkce else None)
    except NotConfigured as e:
        raise HTTPException(400, str(e))
    return {"url": url}


@public.get("/oauth/{platform}/callback")
def oauth_callback(platform: str, request: Request, db: Session = Depends(get_db)):
    from app.publish.registry import PUBLISHERS, save_tokens

    params = request.query_params
    web = get_settings().web_base_url
    if params.get("error"):
        return RedirectResponse(f"{web}/publishing?oauth_error={params.get('error')}")
    st = db.get(OAuthState, params.get("state", ""))
    if not st or st.platform != platform or (datetime.now(timezone.utc) - st.created_at).total_seconds() > 900:
        raise HTTPException(400, "Invalid or expired OAuth state")
    try:
        tokens = PUBLISHERS[platform].exchange_code(params["code"], st.code_verifier)
        acc = save_tokens(db, platform, tokens)
        audit(db, "account.connected", "social_account", acc.id, actor="user", platform=platform)
        db.delete(st)
        db.commit()
    except Exception as e:  # show the reason on the dashboard
        db.rollback()
        return RedirectResponse(f"{web}/publishing?oauth_error={str(e)[:200]}")
    return RedirectResponse(f"{web}/publishing?connected={platform}")


# ------------------------------------------------------------------ media


def _serve(key: str, request: Request):
    st = get_storage()
    path = st.local_path(key)
    if path is None:
        return RedirectResponse(st.presigned_url(key, 600))
    mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    size = path.stat().st_size
    rng = request.headers.get("range")
    if rng and rng.startswith("bytes="):
        a, _, b = rng[6:].partition("-")
        start = int(a or 0)
        end = min(int(b) if b else start + 4 * 1024 * 1024 - 1, size - 1)
        with open(path, "rb") as f:
            f.seek(start)
            data = f.read(end - start + 1)
        return Response(data, status_code=206, media_type=mime, headers={
            "Content-Range": f"bytes {start}-{end}/{size}", "Accept-Ranges": "bytes", "Content-Length": str(len(data))})
    return FileResponse(path, media_type=mime, headers={"Accept-Ranges": "bytes"})


@router.get("/media")
def media(key: str, request: Request):
    if ".." in key or not key.startswith("campaigns/"):
        raise HTTPException(400)
    if not get_storage().exists(key):
        raise HTTPException(404)
    return _serve(key, request)


@public.get("/media/signed")
def media_signed(key: str, exp: int, sig: str, request: Request):
    if exp < time.time() or not secrets.compare_digest(sig, sign_media(key, exp)):
        raise HTTPException(403)
    return _serve(key, request)


@router.get("/costs")
def costs(campaign_id: str | None = None, db: Session = Depends(get_db)):
    q = select(CostEntry.provider, CostEntry.model, CostEntry.purpose, func.sum(CostEntry.cost_usd), func.count()).group_by(
        CostEntry.provider, CostEntry.model, CostEntry.purpose)
    if campaign_id:
        q = q.where(CostEntry.campaign_id == campaign_id)
    return [{"provider": p, "model": m, "purpose": pu, "cost_usd": round(c or 0, 4), "calls": n}
            for p, m, pu, c, n in db.execute(q).all()]
