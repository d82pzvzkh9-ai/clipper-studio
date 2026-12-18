"""Model → JSON helpers (kept explicit so secrets can never leak into responses)."""

from __future__ import annotations

from datetime import date, datetime

from app.models import (Campaign, Caption, Clip, ClipRender, ComplianceReport, Job, Moment, Publication, QCReport,
                        Rulebook, RuleSource, SocialAccount, SourceVideo)


def _v(x):
    if isinstance(x, (datetime, date)):
        return x.isoformat()
    return x


def campaign(c: Campaign, **extra) -> dict:
    return {"id": c.id, "name": c.name, "clip_army_campaign_id": c.clip_army_campaign_id, "brand": c.brand,
            "description": c.description, "status": c.status, "status_reason": c.status_reason,
            "start_date": _v(c.start_date), "end_date": _v(c.end_date), "joined_at": _v(c.joined_at),
            "budget_usd": c.budget_usd, "settings": c.settings or {}, "rules_checked_at": _v(c.rules_checked_at),
            "created_at": _v(c.created_at), **extra}


def rule_source(s: RuleSource) -> dict:
    return {"id": s.id, "campaign_id": s.campaign_id, "kind": s.kind, "title": s.title, "url": s.url,
            "content": s.content, "fetched_at": _v(s.fetched_at), "created_at": _v(s.created_at)}


def rulebook(r: Rulebook) -> dict:
    return {"id": r.id, "campaign_id": r.campaign_id, "version": r.version, "data": r.data, "status": r.status,
            "issues": r.issues, "created_by": r.created_by, "confirmed_by_user": r.confirmed_by_user,
            "created_at": _v(r.created_at)}


def source(s: SourceVideo, **extra) -> dict:
    return {"id": s.id, "campaign_id": s.campaign_id, "title": s.title, "origin": s.origin, "origin_url": s.origin_url,
            "has_file": bool(s.storage_key), "size_bytes": s.size_bytes, "duration": s.duration, "width": s.width,
            "height": s.height, "fps": s.fps, "approved_source": s.approved_source, "status": s.status, "error": s.error,
            "created_at": _v(s.created_at), "deleted_at": _v(s.deleted_at), **extra}


def moment(m: Moment, **extra) -> dict:
    return {"id": m.id, "campaign_id": m.campaign_id, "source_video_id": m.source_video_id, "start": m.start, "end": m.end,
            "title": m.title, "category": m.category, "transcript": m.transcript, "description": m.description,
            "reason": m.reason, "hook": m.hook, "context_notes": m.context_notes, "scores": m.scores,
            "overall": m.overall, "rank": m.rank, "status": m.status, "status_reason": m.status_reason,
            "edited_by_user": m.edited_by_user, "created_at": _v(m.created_at), **extra}


def render(r: ClipRender) -> dict:
    meta = {k: v for k, v in (r.meta or {}).items() if k != "words_out"}
    return {"id": r.id, "platform": r.platform, "attempt": r.attempt, "storage_key": r.storage_key,
            "thumbnail_key": r.thumbnail_key, "subtitle_key": r.subtitle_key, "duration": r.duration, "status": r.status,
            "meta": meta, "created_at": _v(r.created_at)}


def clip(c: Clip, **extra) -> dict:
    return {"id": c.id, "campaign_id": c.campaign_id, "source_video_id": c.source_video_id, "moment_id": c.moment_id,
            "start": c.start, "end": c.end, "status": c.status, "compliance_status": c.compliance_status,
            "publication_status": c.publication_status, "attempts": c.attempts, "edit_plan": c.edit_plan,
            "failure_reason": c.failure_reason, "approval_status": c.approval_status, "approved_at": _v(c.approved_at),
            "created_at": _v(c.created_at), "updated_at": _v(c.updated_at), **extra}


def qc_report(q: QCReport) -> dict:
    return {"id": q.id, "render_id": q.render_id, "attempt": q.attempt, "passed": q.passed, "checks": q.checks,
            "summary": q.summary, "fixes": q.fixes, "created_at": _v(q.created_at)}


def compliance(r: ComplianceReport) -> dict:
    return {"id": r.id, "platform": r.platform, "rulebook_version": r.rulebook_version, "passed": r.passed,
            "checks": r.checks, "created_at": _v(r.created_at)}


def caption(c: Caption) -> dict:
    return {"id": c.id, "platform": c.platform, "title": c.title, "caption": c.caption, "hashtags": c.hashtags,
            "mentions": c.mentions, "disclosure": c.disclosure, "edited_by_user": c.edited_by_user}


def publication(p: Publication, **extra) -> dict:
    return {"id": p.id, "clip_id": p.clip_id, "platform": p.platform, "social_account_id": p.social_account_id,
            "status": p.status, "mode": p.mode, "external_id": p.external_id, "url": p.url, "error": p.error,
            "published_at": _v(p.published_at), "package_key": p.package_key, "created_at": _v(p.created_at),
            "scheduled_for": _v(p.scheduled_for), "growth": p.growth or {},
            "submission_deadline": _v(p.submission_deadline), "submitted_at": _v(p.submitted_at), **extra}


def account(a: SocialAccount) -> dict:
    return {"id": a.id, "platform": a.platform, "display_name": a.display_name, "external_id": a.external_id,
            "status": a.status, "expires_at": _v(a.expires_at), "scopes": a.scopes, "created_at": _v(a.created_at)}


def job(j: Job) -> dict:
    return {"id": j.id, "type": j.type, "payload": j.payload, "status": j.status, "attempts": j.attempts,
            "max_attempts": j.max_attempts, "progress": j.progress, "progress_note": j.progress_note,
            "campaign_id": j.campaign_id, "last_error": j.last_error, "result": j.result, "run_after": _v(j.run_after),
            "created_at": _v(j.created_at), "updated_at": _v(j.updated_at), "finished_at": _v(j.finished_at)}
