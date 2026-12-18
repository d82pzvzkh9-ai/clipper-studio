"""Pipeline job handlers.

campaign.start → source.ingest → source.transcribe → source.analyze → campaign.select
→ clip.render → clip.qc (↺ max 3) → clip.captions → clip.compliance → publish.start → publish.poll

Every handler is idempotent: it can be re-run after a crash without duplicating
work, and each follow-up job is enqueued with an idempotency key.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from app.config import get_settings
from app.db import session_scope
from app.events import audit, log, notify
from app.growth import config as growth_cfg
from app.growth import hooks as growth_hooks
from app.growth import optimizer as growth_opt
from app.growth import scheduler as growth_sched
from app.jobs.queue import BlockedError, JobContext, PermanentError, RetryLater, enqueue, handler
from app.models import (AnalysisRun, Campaign, Caption, Clip, ClipRender, ComplianceReport, MetricSnapshot, Moment,
                        Publication, QCReport, RuleSource, SocialAccount, SourceVideo, Transcript)
from app.services import captions as cap
from app.services import moments as mom
from app.services import qc
from app.services import render as rnd
from app.services.ingest import download, store_source, work_dir_for
from app.services.media import probe
from app.services.rulebook import (CLIP_ARMY_BASELINE, CLIP_ARMY_TERMS_URL, RulebookData, content_hash,
                                   extract_rulebook, latest_rulebook, save_rulebook, validate_rulebook)
from app.services.signals import audio_signals, visual_signals
from app.services.transcribe import text_in_range, transcribe
from app.storage import get_storage, materialize, sha256_file


def _rb(db, campaign_id: str) -> tuple[RulebookData, object]:
    row = latest_rulebook(db, campaign_id)
    if row is None:
        raise BlockedError("Campaign has no rulebook yet. Add the campaign briefing first.")
    return RulebookData(**row.data), row


def _campaign_platforms(c: Campaign, rb: RulebookData) -> list[str]:
    wanted = (c.settings or {}).get("platforms") or rb.allowed_platforms
    return [p for p in wanted if p in rb.allowed_platforms]


def _require_running(db, campaign_id: str) -> Campaign:
    c = db.get(Campaign, campaign_id)
    if c is None:
        raise PermanentError("Campaign was deleted.")
    if c.status in {"paused", "blocked"}:
        raise BlockedError(f"Campaign is {c.status}: {c.status_reason or ''}")
    if c.status == "ended":
        raise PermanentError("Campaign has ended.")
    return c


# ============================================================================ rules


@handler("campaign.extract_rules")
def extract_rules(ctx: JobContext) -> dict:
    cid = ctx.payload["campaign_id"]
    with session_scope() as db:
        sources = list(db.scalars(select(RuleSource).where(RuleSource.campaign_id == cid)))
        if not sources:
            raise BlockedError("No campaign briefing provided. Paste the briefing from the Clip Army campaign page.")
        globals_ = list(db.scalars(select(RuleSource).where(RuleSource.campaign_id.is_(None))))
        for s in sources + globals_:
            db.expunge(s)
    ctx.progress(0.1, "Reading campaign sources")
    rb, injections = extract_rulebook(sources + globals_, campaign_id=cid, job_id=ctx.job_id)
    with session_scope() as db:
        c = db.get(Campaign, cid)
        prev = latest_rulebook(db, cid)
        if prev:  # keep fields the user confirmed manually
            prev_data = RulebookData(**prev.data)
            for name, f in prev_data.fields.items():
                if f.note == "set by user" and rb.fields.get(name, None) is not None and rb.fields[name].status != "contradictory":
                    setattr(rb, name, getattr(prev_data, name))
                    rb.fields[name] = f
        row = save_rulebook(db, c, rb, created_by="ai", source_ids=[s.id for s in sources])
        c.rules_checked_at = datetime.now(timezone.utc)
        audit(db, "rulebook.extracted", "rulebook", row.id, campaign_id=cid, version=row.version, status=row.status)
        if injections:
            notify(db, "warning", "Suspicious instructions found in campaign material",
                   "Ignored: " + " | ".join(injections)[:500], campaign_id=cid)
        if row.status == "blocked":
            notify(db, "warning", f"Rulebook for '{c.name}' needs your input", c.status_reason or "", campaign_id=cid,
                   link=f"/campaigns/{cid}")
        return {"rulebook_version": row.version, "status": row.status, "issues": row.issues}


@handler("maintenance.rules_refresh")
def rules_refresh(ctx: JobContext) -> dict:
    """Re-check URL rule sources; end campaigns past their end date."""
    import httpx

    changed = []
    with session_scope() as db:
        today = datetime.now(timezone.utc).date()
        for c in db.scalars(select(Campaign).where(Campaign.status.in_(["ready", "running", "blocked", "paused"]))):
            if c.end_date and c.end_date < today:
                c.status, c.status_reason = "ended", f"End date {c.end_date} passed"
                notify(db, "info", f"Campaign '{c.name}' ended", campaign_id=c.id)
                audit(db, "campaign.ended", "campaign", c.id, campaign_id=c.id)
                continue
            for s in db.scalars(select(RuleSource).where(RuleSource.campaign_id == c.id, RuleSource.url.is_not(None))):
                try:
                    r = httpx.get(s.url, timeout=30, follow_redirects=True)
                    text = r.text
                except httpx.HTTPError as e:
                    log(db, "warning", f"Rule source unreachable: {s.url}: {e}", campaign_id=c.id)
                    continue
                if r.status_code < 400 and len(text) > 200 and content_hash(text) != s.content_hash:
                    s.content, s.content_hash, s.fetched_at = text[:200_000], content_hash(text), datetime.now(timezone.utc)
                    changed.append(c.id)
            c.rules_checked_at = datetime.now(timezone.utc)
        for cid in set(changed):
            enqueue(db, "campaign.extract_rules", {"campaign_id": cid}, campaign_id=cid,
                    idempotency_key=f"rules:{cid}:{datetime.now(timezone.utc):%Y%m%d%H}")
            notify(db, "warning", "Campaign rules changed", "A rule source changed; the rulebook is being re-read.",
                   campaign_id=cid)
    return {"changed_campaigns": sorted(set(changed))}


def ensure_global_terms(db) -> None:
    """Seed the public Clip Army clipper terms as a global rule source (once)."""
    if db.scalar(select(RuleSource).where(RuleSource.campaign_id.is_(None), RuleSource.kind == "global_terms")):
        return
    text = "Clip Army — Algemene voorwaarden voor clippers, versie 1.1 (16 juni 2026). Baseline rules:\n" + "\n".join(
        f"- [Art. {r['article']}] {r['rule']}" for r in CLIP_ARMY_BASELINE)
    db.add(RuleSource(campaign_id=None, kind="global_terms", title="Clip Army clipper terms v1.1", url=CLIP_ARMY_TERMS_URL,
                      content=text, content_hash=content_hash(text)))


# ============================================================================ orchestration


@handler("campaign.start")
def campaign_start(ctx: JobContext) -> dict:
    cid = ctx.payload["campaign_id"]
    with session_scope() as db:
        c = db.get(Campaign, cid)
        rb, row = _rb(db, cid)
        issues = validate_rulebook(rb)
        blocking = [i.message for i in issues if i.severity == "blocking"]
        if blocking:
            c.status, c.status_reason = "blocked", "; ".join(blocking)
            raise BlockedError("Rulebook has blocking issues: " + "; ".join(blocking))
        sources = list(db.scalars(select(SourceVideo).where(SourceVideo.campaign_id == cid, SourceVideo.deleted_at.is_(None))))
        unapproved = [s.title for s in sources if not s.approved_source]
        if not sources:
            raise BlockedError("Add at least one source video.")
        c.status, c.status_reason = "running", None
        audit(db, "campaign.started", "campaign", cid, campaign_id=cid, actor="user")
        n = 0
        for s in sources:
            if not s.approved_source:
                continue
            nxt = {"pending": "source.ingest", "failed": "source.ingest", "ingested": "source.transcribe",
                   "transcribed": "source.analyze"}.get(s.status)
            if nxt:
                enqueue(db, nxt, {"source_id": s.id}, campaign_id=cid, idempotency_key=f"{nxt}:{s.id}", requeue_finished=True)
                n += 1
        enqueue(db, "campaign.select", {"campaign_id": cid}, campaign_id=cid,
                idempotency_key=f"select:{cid}:{datetime.now(timezone.utc):%Y%m%d%H%M}", delay_seconds=5)
        if unapproved:
            notify(db, "warning", "Some sources skipped", "Not confirmed as campaign-released material: " + ", ".join(unapproved),
                   campaign_id=cid)
    return {"sources_queued": n, "skipped_unapproved": len(unapproved)}


# ============================================================================ sources


@handler("source.ingest")
def source_ingest(ctx: JobContext) -> dict:
    sid = ctx.payload["source_id"]
    with session_scope() as db:
        s = db.get(SourceVideo, sid)
        if s is None or s.deleted_at:
            raise PermanentError("Source was deleted.")
        if not s.approved_source:
            raise BlockedError("Confirm this video is material released for the campaign before processing.")
        _require_running(db, s.campaign_id)
        if s.status not in {"pending", "failed", "ingesting"} and s.storage_key:
            return {"skipped": "already ingested"}
        s.status = "ingesting"
        origin, url, key, cid = s.origin, s.origin_url, s.storage_key, s.campaign_id
    work = work_dir_for(ctx.job_id)
    try:
        if origin == "url":
            ctx.progress(0.05, "Downloading")
            local = download(url, work, progress=lambda f: ctx.progress(0.05 + f * 0.8, "Downloading"))
        else:
            local = materialize(key, work)
        info = store_source(local, cid, sid)
        with session_scope() as db:
            s = db.get(SourceVideo, sid)
            dup = db.scalar(select(SourceVideo).where(SourceVideo.campaign_id == cid, SourceVideo.sha256 == info["sha256"],
                                                      SourceVideo.id != sid))
            if dup:
                s.status, s.error = "failed", f"Duplicate of '{dup.title}'"
                raise PermanentError(f"Duplicate source video (same file as '{dup.title}').")
            if key and key != info["storage_key"]:
                get_storage().delete(key)
            s.storage_key, s.sha256, s.size_bytes = info["storage_key"], info["sha256"], info["size_bytes"]
            s.duration, s.width, s.height, s.fps = info["duration"], info["width"], info["height"], info["fps"]
            s.meta = {**(s.meta or {}), "probe": {k: info[k] for k in ("video_codec", "audio_codec", "bit_rate", "rotation")}}
            s.status, s.error = "ingested", None
            audit(db, "source.ingested", "source_video", sid, campaign_id=cid, duration=info["duration"])
            enqueue(db, "source.transcribe", {"source_id": sid}, campaign_id=cid, idempotency_key=f"source.transcribe:{sid}")
        return {"duration": info["duration"]}
    except PermanentError:
        raise
    except Exception as e:
        with session_scope() as db:
            s = db.get(SourceVideo, sid)
            s.status, s.error = "failed", str(e)[:1000]
        if "IngestError" in type(e).__name__:
            raise PermanentError(str(e)) from e
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


@handler("source.transcribe")
def source_transcribe(ctx: JobContext) -> dict:
    sid = ctx.payload["source_id"]
    with session_scope() as db:
        s = db.get(SourceVideo, sid)
        _require_running(db, s.campaign_id)
        if db.scalar(select(Transcript).where(Transcript.source_video_id == sid)):
            s.status = "transcribed"
            enqueue(db, "source.analyze", {"source_id": sid}, campaign_id=s.campaign_id, idempotency_key=f"source.analyze:{sid}")
            return {"skipped": "transcript exists"}
        s.status = "transcribing"
        key, cid = s.storage_key, s.campaign_id
        rb_row = latest_rulebook(db, cid)
        lang = (rb_row.data.get("language") if rb_row else None) or None
    from app.ai.claude import check_budget, record_cost

    check_budget(cid)
    work = work_dir_for(ctx.job_id)
    try:
        video = materialize(key, work)
        lang = lang if lang and len(lang) == 2 else None
        res, cost = transcribe(video, work, language=lang, progress=lambda f: ctx.progress(f * 0.95, "Transcribing"))
        if cost:
            record_cost(cid, ctx.job_id, "openai", "whisper-1", "transcription", {"minutes": round(cost / 0.006, 2)}, cost)
        with session_scope() as db:
            db.add(Transcript(source_video_id=sid, provider=res["provider"], language=res["language"], text=res["text"],
                              words=res["words"], segments=res["segments"]))
            s = db.get(SourceVideo, sid)
            s.status = "transcribed"
            audit(db, "source.transcribed", "source_video", sid, campaign_id=cid, words=len(res["words"]))
            if not res["words"]:
                s.status, s.error = "failed", "No speech detected"
                raise PermanentError("No speech detected in the video.")
            enqueue(db, "source.analyze", {"source_id": sid}, campaign_id=cid, idempotency_key=f"source.analyze:{sid}")
        return {"words": len(res["words"]), "language": res["language"]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


@handler("source.analyze")
def source_analyze(ctx: JobContext) -> dict:
    from app.services.learning import get_learning

    sid = ctx.payload["source_id"]
    with session_scope() as db:
        s = db.get(SourceVideo, sid)
        c = _require_running(db, s.campaign_id)
        rb, _ = _rb(db, c.id)
        tr = db.scalar(select(Transcript).where(Transcript.source_video_id == sid))
        words, key, duration, cid = list(tr.words), s.storage_key, s.duration, c.id
        platforms = _campaign_platforms(c, rb)
        learning = get_learning(db, cid)
        run = db.scalar(select(AnalysisRun).where(AnalysisRun.source_video_id == sid).order_by(AnalysisRun.created_at.desc()))
        signals = dict(run.signals) if run and run.signals.get("video") else None
        if run is None or signals is None:
            run = AnalysisRun(source_video_id=sid, status="running", model=get_settings().claude_model)
            db.add(run)
            db.flush()
        run_id = run.id
        s.status = "analyzing"
    work = work_dir_for(ctx.job_id)
    try:
        video = materialize(key, work)
        if signals is None:
            ctx.progress(0.02, "Audio analysis")
            a = audio_signals(video, words)
            ctx.progress(0.08, "Visual analysis")
            v = visual_signals(video, fps=1.0, width=320, total=duration,
                               progress=lambda f: ctx.progress(0.08 + 0.17 * f, "Visual analysis"))
            signals = {"audio": a, "video": v}
            with session_scope() as db:  # checkpoint: survives a crash in the AI stage
                db.get(AnalysisRun, run_id).signals = signals
        min_s, max_s = mom.duration_range(rb.model_dump(mode="json"), platforms)
        with session_scope() as db:
            growth_hint = growth_opt.prompt_hint(db)
            hook_bonus = growth_opt.get_priors(db).get("hook_bonus") or {}
        ctx_text = mom.campaign_context(rb.model_dump(mode="json"), learning.get("insights"), min_s, max_s, growth_hint)
        ctx.progress(0.25, "Finding moments")
        cands, summaries = mom.scan(words, signals, duration, ctx_text, campaign_id=cid, job_id=ctx.job_id,
                                    progress=lambda f: ctx.progress(0.25 + 0.35 * f, "Finding moments"))
        target = int((c.settings or {}).get("clips_per_source", 5))
        cands = sorted(cands, key=lambda x: -x.quick_score)[: max(6, target * 3)]
        ctx.progress(0.6, f"Judging {len(cands)} candidates")
        judged = mom.judge(cands, words, signals, video, duration, ctx_text, campaign_id=cid, job_id=ctx.job_id,
                           progress=lambda f: ctx.progress(0.6 + 0.35 * f, "Judging candidates"))
        weights = learning.get("weights") or mom.DEFAULT_WEIGHTS
        bonus = learning.get("category_bonus") or {}
        with session_scope() as db:
            # replace earlier un-clipped candidates for this source
            clipped = set(db.scalars(select(Clip.moment_id).where(Clip.source_video_id == sid)))
            db.execute(delete(Moment).where(Moment.source_video_id == sid, Moment.id.not_in(clipped) if clipped else True,
                                            Moment.edited_by_user.is_(False)))
            n = 0
            for jd in judged:
                start, end = mom.snap_boundaries(jd.start, jd.end, words, signals, min_s, max_s, duration)
                scores = jd.scores.model_dump()
                hook_type = growth_hooks.normalise(jd.hook_type)
                overall = round(min(10, mom.overall_score(scores, weights) + bonus.get(jd.category, 0) * 0.5
                                    + hook_bonus.get(hook_type, 0)), 2)
                status, reason = "candidate", None
                if not jd.keep:
                    status, reason = "rejected", jd.reject_reason or "Rejected by editor pass"
                elif not jd.standalone or not jd.meaning_preserved:
                    status, reason = "rejected", "Needs missing context or would change meaning"
                elif scores["context_clarity"] < 5 or scores["campaign_suitability"] < 5:
                    status, reason = "rejected", "Low context clarity or campaign suitability"
                db.add(Moment(campaign_id=cid, source_video_id=sid, analysis_run_id=run_id, start=start, end=end,
                              title=jd.title[:300], category=jd.category, transcript=text_in_range(words, start, end),
                              description=jd.description, reason=jd.reason, hook=jd.hook, hook_type=hook_type,
                              context_notes=f"{jd.context_notes} | Speakers: {jd.speakers}", scores=scores,
                              overall=overall, status=status, status_reason=reason))
                n += 1
            run = db.get(AnalysisRun, run_id)
            run.status, run.summary = "done", "\n".join(summaries)
            s = db.get(SourceVideo, sid)
            s.status = "analyzed"
            audit(db, "source.analyzed", "source_video", sid, campaign_id=cid, moments=n)
            enqueue(db, "campaign.select", {"campaign_id": cid}, campaign_id=cid,
                    idempotency_key=f"select:{cid}:{sid}:{run_id}")
        return {"candidates": len(cands), "moments": n}
    except Exception:
        with session_scope() as db:
            r = db.get(AnalysisRun, run_id)
            if r and r.status == "running":
                r.status = "failed"
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


@handler("campaign.select")
def campaign_select(ctx: JobContext) -> dict:
    """Rank all moments of the campaign, remove duplicates, select the best and create clips."""
    cid = ctx.payload["campaign_id"]
    with session_scope() as db:
        c = _require_running(db, cid)
        per_source = int((c.settings or {}).get("clips_per_source", 5))
        max_total = int((c.settings or {}).get("max_clips", 20))
        min_overall = float((c.settings or {}).get("min_overall", mom.MIN_OVERALL))
        moments = list(db.scalars(select(Moment).where(Moment.campaign_id == cid,
                                                       Moment.status.in_(["candidate", "selected", "duplicate"]))))
        items = [{"id": m.id, "start": m.start, "end": m.end, "transcript": m.transcript, "overall": m.overall,
                  "source_video_id": m.source_video_id, "title": m.title, "status": m.status if m.status == "selected" else "candidate",
                  "status_reason": None} for m in moments]
        items = mom.dedupe(items)
        by_id = {m.id: m for m in moments}
        existing_clips = {cl.moment_id for cl in db.scalars(select(Clip).where(Clip.campaign_id == cid))}
        selected_count = len(existing_clips)
        per_src: dict[str, int] = {}
        for mid in existing_clips:
            if mid in by_id:
                per_src[by_id[mid].source_video_id] = per_src.get(by_id[mid].source_video_id, 0) + 1
        created = 0
        for rank, it in enumerate(items, 1):
            m = by_id[it["id"]]
            m.rank = rank
            if m.id in existing_clips:
                m.status = "selected"
                continue
            if it["status"] == "duplicate":
                m.status, m.status_reason = "duplicate", it["status_reason"]
                continue
            if m.overall < min_overall:
                m.status, m.status_reason = "candidate", f"Below quality bar ({m.overall} < {min_overall})"
                continue
            if per_src.get(m.source_video_id, 0) >= per_source or selected_count >= max_total:
                m.status, m.status_reason = "candidate", "Limit of clips reached"
                continue
            m.status, m.status_reason = "selected", None
            clip = Clip(campaign_id=cid, source_video_id=m.source_video_id, moment_id=m.id, start=m.start, end=m.end,
                        edit_plan={"hook_text": hook_title(m.hook)} if hook_title(m.hook) else {})
            db.add(clip)
            db.flush()
            per_src[m.source_video_id] = per_src.get(m.source_video_id, 0) + 1
            selected_count += 1
            created += 1
            audit(db, "moment.selected", "moment", m.id, campaign_id=cid, overall=m.overall, rank=rank)
            enqueue(db, "clip.render", {"clip_id": clip.id}, campaign_id=cid, idempotency_key=f"render:{clip.id}:1")
        if created == 0 and selected_count == 0 and moments:
            best = max((m.overall for m in moments if m.status == "candidate"), default=None)
            notify(db, "warning", "No moment reached the quality bar",
                   f"{len(moments)} moments found, best score {best} (bar {min_overall}). Lower 'min_overall' in the "
                   "campaign settings or pick a moment by hand on the Moments page.", campaign_id=cid)
    return {"clips_created": created}


# ============================================================================ clips


def _load_clip_ctx(db, clip_id: str):
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise PermanentError("Clip deleted")
    s = db.get(SourceVideo, clip.source_video_id)
    tr = db.scalar(select(Transcript).where(Transcript.source_video_id == s.id))
    run = db.scalar(select(AnalysisRun).where(AnalysisRun.source_video_id == s.id).order_by(AnalysisRun.created_at.desc()))
    return clip, s, tr, run


def hook_title(hook: str | None, max_chars: int = 70) -> str | None:
    """On-screen hook for the first 3 s, from the editor pass's hook line (quotes and trailing dots removed)."""
    t = (hook or "").strip().strip('"\'“”‘’').rstrip("…").strip()
    return t if 0 < len(t) <= max_chars else None


def corrected_words(words: list[dict], corrections: dict | None) -> list[dict]:
    """Apply subtitle corrections. Keys may be one word or a phrase ("achter je slaap" -> "acht uur slaap");
    a phrase is replaced in place and keeps the timing of the words it covers."""
    if not corrections:
        return words
    strip = ".,!?;:\"'"
    rules = sorted((([t.strip(strip) for t in k.lower().split() if t.strip(strip)], v)
                    for k, v in corrections.items() if k.strip(strip)), key=lambda r: -len(r[0]))
    keys = [w["w"].lower().strip(strip) for w in words]
    out, i = [], 0
    while i < len(words):
        for toks, repl in rules:
            if keys[i:i + len(toks)] == toks:
                last = words[i + len(toks) - 1]
                punct = last["w"][len(last["w"].rstrip(strip)):]
                # keep the original punctuation unless the correction already brings its own ("nemen?" + "?" -> "??")
                text = repl if repl.rstrip(strip) != repl else repl + punct
                out.append({**words[i], "w": text, "e": last["e"]})
                i += len(toks)
                break
        else:
            out.append(words[i])
            i += 1
    return out


@handler("clip.render")
def clip_render(ctx: JobContext) -> dict:
    cid_ = ctx.payload["clip_id"]
    with session_scope() as db:
        clip, s, tr, run = _load_clip_ctx(db, cid_)
        c = _require_running(db, clip.campaign_id)
        rb, _ = _rb(db, c.id)
        if clip.status in {"failed", "published"}:
            return {"skipped": clip.status}
        clip.status = "rendering"
        clip.attempts = clip.attempts + 1 if ctx.payload.get("count_attempt", True) else clip.attempts
        attempt = clip.attempts
        plan, start, end = dict(clip.edit_plan or {}), clip.start, clip.end
        key, words, signals = s.storage_key, list(tr.words), dict(run.signals) if run else {}
        info = {"width": s.width, "height": s.height}
        disclosure = cap.disclosure_for(rb)
        campaign_id = c.id
    work = work_dir_for(ctx.job_id)
    try:
        video = materialize(key, work)
        if not plan.get("segments") or ctx.payload.get("rebuild_plan"):
            keep = plan
            plan = rnd.default_plan(start, end, words, signals, video, info, disclosure=disclosure,
                                    remove_silence=keep.get("remove_silence", True))
            for k in ("layout", "subtitle_corrections", "emphasis", "version", "subtitle_position", "uppercase", "hook_text"):
                if k in keep and (k != "layout" or keep.get("layout_forced")):
                    plan[k] = keep[k]
        # The ad disclosure goes in the caption (first line) and the paid-partnership toggle, not in the video,
        # unless BURN_IN_DISCLOSURE is set.
        plan["disclosure"] = disclosure if get_settings().burn_in_disclosure else None
        ctx.progress(0.2, "Rendering")
        out = work / f"clip_{attempt}.mp4"
        words_c = corrected_words(words, plan.get("subtitle_corrections"))
        res = rnd.render(video, out, plan, words_c, work)
        base = f"campaigns/{campaign_id}/clips/{cid_}/v{attempt}"
        st = get_storage()
        st.put_file(f"{base}.mp4", out)
        st.put_file(f"{base}.ass", res["ass"])
        st.put_file(f"{base}.jpg", res["thumbnail"])
        phash = rnd.perceptual_hash(out, at=min(1.0, res["duration"] / 2))
        with session_scope() as db:
            # duplicate protection against own earlier clips (Clip Army Art. 7: no reposting)
            for other in db.scalars(select(Clip).where(Clip.campaign_id == campaign_id, Clip.id != cid_, Clip.phash.is_not(None))):
                if rnd.hamming(other.phash, phash) <= 3 and abs((other.end - other.start) - (end - start)) < 2 and \
                        other.source_video_id == s.id and mom.iou(other.start, other.end, start, end) > 0.3:
                    cl = db.get(Clip, cid_)
                    cl.status, cl.failure_reason = "failed", "Duplicate of an existing clip"
                    raise PermanentError("Rendered clip duplicates an existing clip.")
            for r in db.scalars(select(ClipRender).where(ClipRender.clip_id == cid_, ClipRender.status == "done")):
                r.status = "superseded"
            r = ClipRender(clip_id=cid_, platform="universal", attempt=attempt, storage_key=f"{base}.mp4",
                           subtitle_key=f"{base}.ass", thumbnail_key=f"{base}.jpg", duration=res["duration"],
                           width=1080, height=1920, sha256=sha256_file(out), status="done",
                           meta={"layout": res["layout"], "fps": res["fps"], "disclosure": plan["disclosure"],
                                 "words_out": res["words_out"], "face_coverage": plan.get("face_coverage")})
            db.add(r)
            cl = db.get(Clip, cid_)
            cl.edit_plan, cl.status, cl.phash = plan, "qc", phash
            db.flush()
            audit(db, "clip.rendered", "clip", cid_, campaign_id=campaign_id, attempt=attempt, render_id=r.id)
            enqueue(db, "clip.qc", {"clip_id": cid_, "render_id": r.id}, campaign_id=campaign_id,
                    idempotency_key=f"qc:{r.id}")
        return {"render_id": r.id, "duration": res["duration"], "layout": res["layout"]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


@handler("clip.qc")
def clip_qc(ctx: JobContext) -> dict:
    from app.ai.claude import record_cost

    clip_id, render_id = ctx.payload["clip_id"], ctx.payload["render_id"]
    with session_scope() as db:
        clip, s, tr, run = _load_clip_ctx(db, clip_id)
        c = _require_running(db, clip.campaign_id)
        rb, _ = _rb(db, c.id)
        r = db.get(ClipRender, render_id)
        if db.scalar(select(QCReport).where(QCReport.render_id == render_id)):
            return {"skipped": "already reviewed"}
        platforms = _campaign_platforms(c, rb)
        min_s, max_s = mom.duration_range(rb.model_dump(mode="json"), platforms)
        words = list(tr.words)
        key, meta, attempt = r.storage_key, dict(r.meta), clip.attempts
        start, end, plan, campaign_id = clip.start, clip.end, dict(clip.edit_plan), c.id
        ctx_text = mom.campaign_context(rb.model_dump(mode="json"), None, min_s, max_s)
        src_duration = s.duration
    work = work_dir_for(ctx.job_id)
    try:
        path = materialize(key, work)
        ctx.progress(0.1, "Technical checks")
        checks = qc.tech_checks(path, min_s=min_s, max_s=max_s)
        ctx.progress(0.3, "Re-transcribing for subtitle check")
        try:
            re_res, cost = transcribe(path, work)
            if cost:
                record_cost(campaign_id, ctx.job_id, "openai", "whisper-1", "qc_retranscribe", {}, cost)
            retr = re_res["words"]
        except Exception as e:  # subtitle check degrades to timing-only, recorded as warning
            retr = None
            checks.append(qc.Check(name="retranscription", passed=False, severity="warning", detail=str(e)[:200]))
        checks += qc.subtitle_checks(meta.get("words_out") or [], probe(path)["duration"], retr)
        vis = qc.visibility_check(path, meta.get("layout", "track"), meta.get("face_coverage"))
        checks.append(vis)
        ctx.progress(0.6, "AI review")
        subtitle_text = " ".join(w["w"] for w in meta.get("words_out") or [])
        review = qc.ai_review(frames=qc.sample_frames(path), subtitle_text=subtitle_text,
                              before=text_in_range(words, max(0, start - 30), start),
                              after=text_in_range(words, end, end + 20), clip_s=probe(path)["duration"], ctx=ctx_text,
                              campaign_id=campaign_id, job_id=ctx.job_id)
        checks += qc.review_checks(review)
        if retr:
            qc.drop_unsupported_corrections(review, checks, retr)
        ok = qc.passed(checks)
        with session_scope() as db:
            rep = QCReport(clip_id=clip_id, render_id=render_id, attempt=attempt, passed=ok,
                           checks=[ch.model_dump() for ch in checks], summary=review.verdict,
                           fixes=review.fixes.model_dump())
            db.add(rep)
            rr = db.get(ClipRender, render_id)
            rr.meta = {**rr.meta, "subject_visible": vis.passed}
            cl = db.get(Clip, clip_id)
            if ok:
                cl.status, cl.failure_reason = "ready", None
                audit(db, "clip.qc_passed", "clip", clip_id, campaign_id=campaign_id, attempt=attempt)
                enqueue(db, "clip.captions", {"clip_id": clip_id}, campaign_id=campaign_id, idempotency_key=f"captions:{clip_id}")
                return {"passed": True}
            failed_names = [ch.name for ch in checks if not ch.passed and ch.severity == "blocking"]
            # One extra round when the only problem left is subtitle words the reviewer has already corrected:
            # that re-render is cheap and nearly always passes (live test: two good clips failed on this alone).
            subtitle_only = failed_names == ["ai_subtitles_ok"] and bool(review.fixes.subtitle_corrections)
            if attempt >= qc.MAX_ATTEMPTS + (1 if subtitle_only else 0):
                cl.status = "failed"
                cl.failure_reason = f"Failed QC after {attempt} attempts: {', '.join(failed_names)}. {review.verdict}"
                audit(db, "clip.failed", "clip", clip_id, campaign_id=campaign_id, checks=failed_names)
                notify(db, "warning", "Clip failed quality control", cl.failure_reason[:500], campaign_id=campaign_id,
                       link=f"/clips/{clip_id}")
                return {"passed": False, "final": True}
            # automatic re-edit
            new_start, new_end, new_plan = qc.apply_fixes(plan, review.fixes, clip_start=start, clip_end=end, words=words,
                                                          source_duration=src_duration)
            if review.fixes.layout:
                new_plan["layout_forced"] = True
            new_start, new_end = mom.snap_boundaries(new_start, new_end, words, {}, min_s, max_s, src_duration)
            rebuild = (new_start, new_end) != (start, end) or new_plan.get("remove_silence") != plan.get("remove_silence")
            cl.start, cl.end, cl.edit_plan = new_start, new_end, new_plan
            cl.status = "queued"
            audit(db, "clip.qc_failed", "clip", clip_id, campaign_id=campaign_id, attempt=attempt, checks=failed_names)
            enqueue(db, "clip.render", {"clip_id": clip_id, "rebuild_plan": rebuild or not new_plan.get("layout_forced")},
                    campaign_id=campaign_id, idempotency_key=f"render:{clip_id}:{attempt + 1}:{render_id}")
            return {"passed": False, "retrying": True, "failed": failed_names}
    finally:
        shutil.rmtree(work, ignore_errors=True)


@handler("clip.captions")
def clip_captions(ctx: JobContext) -> dict:
    clip_id = ctx.payload["clip_id"]
    with session_scope() as db:
        clip = db.get(Clip, clip_id)
        c = _require_running(db, clip.campaign_id)
        rb, _ = _rb(db, c.id)
        m = db.get(Moment, clip.moment_id)
        platforms = _campaign_platforms(c, rb)
        existing = {x.platform for x in db.scalars(select(Caption).where(Caption.clip_id == clip_id, Caption.edited_by_user.is_(True)))}
        todo = [p for p in platforms if p not in existing]
        title, desc, transcript, cid = m.title, m.description, m.transcript, c.id
    if todo:
        caps = cap.generate_captions(rb=rb, platforms=todo, clip_title=title, clip_transcript=transcript,
                                     clip_description=desc, campaign_id=cid, job_id=ctx.job_id)
        with session_scope() as db:
            for p, d in caps.items():
                row = db.scalar(select(Caption).where(Caption.clip_id == clip_id, Caption.platform == p))
                if row is None:
                    row = Caption(clip_id=clip_id, platform=p, caption="")
                    db.add(row)
                row.title, row.caption, row.hashtags, row.mentions, row.disclosure = (
                    d["title"], d["caption"], d["hashtags"], d["mentions"], d["disclosure"])
    with session_scope() as db:
        enqueue(db, "clip.compliance", {"clip_id": clip_id}, campaign_id=cid,
                idempotency_key=f"compliance:{clip_id}:{datetime.now(timezone.utc):%Y%m%d%H%M%S}")
    return {"platforms": todo}


def run_compliance(db, clip_id: str, *, job_id: str | None, use_ai: bool = True) -> dict[str, list[dict]]:
    clip = db.get(Clip, clip_id)
    c = db.get(Campaign, clip.campaign_id)
    rb, row = _rb(db, c.id)
    s = db.get(SourceVideo, clip.source_video_id)
    render = db.scalar(select(ClipRender).where(ClipRender.clip_id == clip_id, ClipRender.status == "done")
                       .order_by(ClipRender.created_at.desc()))
    last_qc = db.scalar(select(QCReport).where(QCReport.clip_id == clip_id).order_by(QCReport.created_at.desc()))
    m = db.get(Moment, clip.moment_id)
    results = {}
    content_verdict = None
    for p in _campaign_platforms(c, rb) or rb.allowed_platforms:
        caption = db.scalar(select(Caption).where(Caption.clip_id == clip_id, Caption.platform == p))
        capd = {"caption": caption.caption} if caption else None
        checks = cap.compliance_checks(
            rb=rb, platform=p, clip={"start": clip.start, "end": clip.end}, caption=capd,
            render_meta={**(render.meta if render else {}), "duration": render.duration if render else None},
            campaign={"start_date": c.start_date, "end_date": c.end_date, "joined_at": c.joined_at},
            source_approved=s.approved_source, qc_passed=bool(last_qc and last_qc.passed))
        if use_ai and caption:
            if content_verdict is None:
                content_verdict = cap.content_check(rb=rb, transcript=m.transcript, caption=caption.caption,
                                                    campaign_id=c.id, job_id=job_id)
            checks.append({"name": "content_restrictions", "passed": content_verdict.passed and not content_verdict.violations,
                           "detail": "; ".join(content_verdict.violations) or "no violations found"})
        db.add(ComplianceReport(clip_id=clip_id, platform=p, rulebook_id=row.id, rulebook_version=row.version,
                                passed=all(ch["passed"] for ch in checks), checks=checks))
        results[p] = checks
    any_pass = any(all(ch["passed"] for ch in chs) for chs in results.values())
    clip.compliance_status = "passed" if any_pass else "blocked"
    return results


@handler("clip.compliance")
def clip_compliance(ctx: JobContext) -> dict:
    clip_id = ctx.payload["clip_id"]
    with session_scope() as db:
        clip = db.get(Clip, clip_id)
        c = _require_running(db, clip.campaign_id)
        results = run_compliance(db, clip_id, job_id=ctx.job_id)
        audit(db, "clip.compliance_checked", "clip", clip_id, campaign_id=c.id, status=clip.compliance_status)
        auto = (c.settings or {}).get("auto_publish", False)
        mode = (c.settings or {}).get("publish_mode", "private")
        queued = []
        for p, chs in results.items():
            if not all(ch["passed"] for ch in chs):
                continue
            if auto:
                acc_id = ((c.settings or {}).get("accounts") or {}).get(p)
                if acc_id:
                    delay = 0.0
                    if growth_cfg.get_config(db)["scheduler_enabled"]:
                        pub = growth_sched.reserve(db, clip_id, p, mode=mode, account_id=acc_id)
                        if pub is None:
                            notify(db, "warning", f"No {p} posting slot available",
                                   "Daily caps are full for the next two weeks or the campaign ends first.",
                                   campaign_id=c.id, link=f"/clips/{clip_id}")
                            continue
                        if pub.scheduled_for:
                            delay = max(0.0, (pub.scheduled_for - datetime.now(timezone.utc)).total_seconds())
                    enqueue(db, "publish.start", {"clip_id": clip_id, "platform": p, "account_id": acc_id, "mode": mode},
                            campaign_id=c.id, idempotency_key=f"publish:{clip_id}:{p}:{acc_id}", delay_seconds=delay)
                    queued.append(p)
        blocked = {p: [ch["name"] for ch in chs if not ch["passed"]] for p, chs in results.items()}
        return {"status": clip.compliance_status, "blocked": blocked, "publish_queued": queued}


# ============================================================================ publishing


@handler("publish.start")
def publish_start(ctx: JobContext) -> dict:
    from app.publish.base import NotConfigured, PublishError
    from app.publish.registry import access_token, get_publisher

    clip_id, platform, acc_id = ctx.payload["clip_id"], ctx.payload["platform"], ctx.payload["account_id"]
    mode = ctx.payload.get("mode", "private")
    idem = f"{clip_id}:{platform}:{acc_id}"
    with session_scope() as db:
        clip = db.get(Clip, clip_id)
        c = _require_running(db, clip.campaign_id)
        pub = db.scalar(select(Publication).where(Publication.idempotency_key == idem))
        if pub and pub.status in {"uploading", "processing", "published", "draft_ready"}:
            return {"skipped": f"publication already {pub.status}"}
        if pub and pub.status == "scheduled" and pub.scheduled_for:
            wait = (pub.scheduled_for - datetime.now(timezone.utc)).total_seconds()
            if wait > 60:  # rescheduled after the job was queued
                raise RetryLater(wait, f"scheduled for {pub.scheduled_for.isoformat()}")
        # Fresh gate right before publishing (rules may have changed since compliance ran)
        results = run_compliance(db, clip_id, job_id=ctx.job_id, use_ai=False)
        failed = [ch for ch in results.get(platform, [{"name": "platform", "passed": False, "detail": "not allowed"}])
                  if not ch["passed"]]
        last = db.scalar(select(ComplianceReport).where(ComplianceReport.clip_id == clip_id, ComplianceReport.platform == platform,
                                                        ComplianceReport.checks.is_not(None)).order_by(ComplianceReport.created_at.asc()))
        content_ok = any(ch["name"] == "content_restrictions" and ch["passed"] for ch in (last.checks if last else []))
        if not content_ok:
            failed.append({"name": "content_restrictions", "detail": "content check has not passed"})
        if clip.status != "ready":
            failed.append({"name": "clip_status", "detail": f"clip is {clip.status}"})
        if pub is None:
            pub = Publication(clip_id=clip_id, platform=platform, social_account_id=acc_id, idempotency_key=idem, mode=mode)
            db.add(pub)
            db.flush()
        if failed:
            pub.status, pub.error = "blocked", "; ".join(f"{f['name']}: {f['detail']}" for f in failed)
            raise BlockedError(f"Publishing blocked for {platform}: {pub.error}")
        acc = db.get(SocialAccount, acc_id)
        if acc is None or acc.platform != platform or acc.status != "active":
            pub.status, pub.error = "blocked", "Social account missing or not active"
            raise BlockedError(pub.error)
        token = access_token(db, acc)
        meta = dict(acc.meta or {})
        render = db.scalar(select(ClipRender).where(ClipRender.clip_id == clip_id, ClipRender.status == "done")
                           .order_by(ClipRender.created_at.desc()))
        caption = db.scalar(select(Caption).where(Caption.clip_id == clip_id, Caption.platform == platform))
        capd = {"caption": caption.caption, "title": caption.title, "hashtags": caption.hashtags}
        pub.status, pub.render_id, pub.mode, pub.error = "uploading", render.id, mode, None
        key, duration, pub_id, cid = render.storage_key, render.duration, pub.id, c.id
        rb_ai = latest_rulebook(db, cid).data.get("ai_editing_notes")
    work = work_dir_for(ctx.job_id)
    try:
        path = materialize(key, work)
        pubr = get_publisher(platform)
        res = pubr.upload(access_token=token, meta=meta, video=path, caption=capd, mode=mode,
                          options={"duration": duration, "paid_partnership": True, "is_aigc": False, "ai_notes": rb_ai})
        with session_scope() as db:
            pub = db.get(Publication, pub_id)
            pub.status, pub.external_id, pub.response = res.status, res.external_id, res.response
            audit(db, "publication.uploaded", "publication", pub_id, campaign_id=cid, platform=platform, mode=mode)
            enqueue(db, "publish.poll", {"publication_id": pub_id}, campaign_id=cid, idempotency_key=f"poll:{pub_id}",
                    delay_seconds=res.poll_after, max_attempts=6)
        return {"external_id": res.external_id}
    except NotConfigured as e:
        _pub_fail(pub_id, str(e), "blocked")
        raise BlockedError(str(e)) from e
    except PublishError as e:
        _pub_fail(pub_id, str(e), "queued" if e.retryable else "failed")
        if e.retryable:
            raise
        raise PermanentError(str(e)) from e
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _pub_fail(pub_id: str, err: str, status: str) -> None:
    with session_scope() as db:
        pub = db.get(Publication, pub_id)
        pub.status, pub.error = status, err[:2000]
        if status == "failed":
            notify(db, "error", f"Publishing to {pub.platform} failed", err[:400], link=f"/clips/{pub.clip_id}")


@handler("publish.poll")
def publish_poll(ctx: JobContext) -> dict:
    from app.publish.registry import access_token, get_publisher

    pid = ctx.payload["publication_id"]
    with session_scope() as db:
        pub = db.get(Publication, pid)
        if pub.status in {"published", "failed", "draft_ready"}:
            return {"status": pub.status}
        acc = db.get(SocialAccount, pub.social_account_id)
        token = access_token(db, acc)
        meta, ext, resp, platform = dict(acc.meta or {}), pub.external_id, dict(pub.response or {}), pub.platform
        age = (datetime.now(timezone.utc) - pub.created_at).total_seconds()
    res = get_publisher(platform).status(access_token=token, meta=meta, external_id=ext, response=resp)
    with session_scope() as db:
        pub = db.get(Publication, pid)
        clip = db.get(Clip, pub.clip_id)
        pub.response = res.response
        if res.status == "published":
            pub.status, pub.url, pub.external_id = "published", res.url, res.external_id or pub.external_id
            pub.published_at = datetime.now(timezone.utc)
            clip.publication_status = "published"
            audit(db, "publication.confirmed", "publication", pid, campaign_id=clip.campaign_id, url=res.url)
            notify(db, "info", f"Published on {platform}", res.url or "", campaign_id=clip.campaign_id, link=f"/clips/{clip.id}")
            return {"status": "published", "url": res.url}
        if res.status == "draft_ready":
            pub.status = "draft_ready"
            notify(db, "info", f"{platform} draft ready", "Open the app to finish posting.", campaign_id=clip.campaign_id)
            return {"status": "draft_ready"}
        if res.status == "failed":
            pub.status, pub.error = "failed", json.dumps(res.response)[:2000]
            clip.publication_status = "failed"
            notify(db, "error", f"{platform} rejected the upload", pub.error[:400], campaign_id=clip.campaign_id,
                   link=f"/clips/{clip.id}")
            return {"status": "failed"}
        pub.status = "processing"
    if age > 6 * 3600:
        raise PermanentError("Platform did not confirm publication within 6 hours.")
    raise RetryLater(res.poll_after, f"{platform} still processing")


@handler("publish.package")
def publish_package(ctx: JobContext) -> dict:
    """Ready-to-post package (video + caption + metadata) for manual posting."""
    clip_id, platform = ctx.payload["clip_id"], ctx.payload["platform"]
    with session_scope() as db:
        clip = db.get(Clip, clip_id)
        render = db.scalar(select(ClipRender).where(ClipRender.clip_id == clip_id, ClipRender.status == "done")
                           .order_by(ClipRender.created_at.desc()))
        caption = db.scalar(select(Caption).where(Caption.clip_id == clip_id, Caption.platform == platform))
        if not render or not caption or clip.status != "ready":
            raise BlockedError("Clip must pass QC and have a caption before packaging.")
        rep = db.scalar(select(ComplianceReport).where(ComplianceReport.clip_id == clip_id, ComplianceReport.platform == platform)
                        .order_by(ComplianceReport.created_at.desc()))
        key, cid = render.storage_key, clip.campaign_id
        meta = {"platform": platform, "title": caption.title, "caption": caption.caption, "hashtags": caption.hashtags,
                "mentions": caption.mentions, "disclosure": caption.disclosure, "paid_partnership": True,
                "compliance": rep.checks if rep else None,
                "reminder": "Turn on the platform's paid-partnership / branded-content label when posting. "
                            "Submit the post link in Clip Army after posting."}
    work = work_dir_for(ctx.job_id)
    try:
        path = materialize(key, work)
        z = work / f"{clip_id}_{platform}.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.write(path, f"clip_{platform}.mp4")
            zf.writestr("caption.txt", caption_text(meta))
            zf.writestr("metadata.json", json.dumps(meta, indent=2, ensure_ascii=False, default=str))
        k = f"campaigns/{cid}/packages/{clip_id}_{platform}.zip"
        get_storage().put_file(k, z)
        with session_scope() as db:
            idem = f"{clip_id}:{platform}:package"
            pub = db.scalar(select(Publication).where(Publication.idempotency_key == idem))
            if pub is None:
                pub = Publication(clip_id=clip_id, platform=platform, idempotency_key=idem, mode="package")
                db.add(pub)
            pub.status, pub.package_key = "package_ready", k
        return {"package_key": k}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def caption_text(meta: dict) -> str:
    return (meta.get("title") + "\n\n" if meta.get("title") else "") + meta["caption"] + "\n"


# ============================================================================ maintenance


@handler("maintenance.publication_status")
def publication_status_sweep(ctx: JobContext) -> dict:
    with session_scope() as db:
        n = 0
        for pub in db.scalars(select(Publication).where(Publication.status.in_(["processing", "uploading"]))):
            enqueue(db, "publish.poll", {"publication_id": pub.id}, idempotency_key=f"poll:{pub.id}", requeue_finished=True)
            n += 1
    return {"requeued": n}


@handler("maintenance.metrics_poll")
def metrics_poll(ctx: JobContext) -> dict:
    from app.publish.registry import access_token, get_publisher
    from app.services.learning import learn, save_learning

    since = datetime.now(timezone.utc) - timedelta(days=45)
    done = errors = 0
    campaigns = set()
    with session_scope() as db:
        pubs = [(p.id, p.platform, p.external_id, p.social_account_id) for p in db.scalars(
            select(Publication).where(Publication.status == "published", Publication.published_at >= since))]
    for pid, platform, ext, acc_id in pubs:
        try:
            with session_scope() as db:
                acc = db.get(SocialAccount, acc_id)
                if not acc:
                    continue
                token, meta = access_token(db, acc), dict(acc.meta or {})
            m = get_publisher(platform).metrics(access_token=token, meta=meta, external_id=ext)
            with session_scope() as db:
                db.add(MetricSnapshot(publication_id=pid, views=m.views, likes=m.likes, comments=m.comments, shares=m.shares,
                                      saves=m.saves, avg_watch_seconds=m.avg_watch_seconds,
                                      completion_rate=m.completion_rate, extra=m.extra))
                pub = db.get(Publication, pid)
                campaigns.add(db.get(Clip, pub.clip_id).campaign_id)
            done += 1
        except Exception as e:  # one failing account must not stop the others
            errors += 1
            ctx.log(f"metrics for {platform} {ext} failed: {e}", level="warning")
    with session_scope() as db:
        for cid in campaigns | {None}:
            save_learning(db, cid, learn(db, cid))
    return {"snapshots": done, "errors": errors}


@handler("maintenance.growth_analyze")
def growth_analyze(ctx: JobContext) -> dict:
    """Daily: analyst report, hook/duration priors for the moment finder, schedule proposals."""
    with session_scope() as db:
        return growth_opt.run(db, use_ai=bool(get_settings().anthropic_api_key))


@handler("maintenance.retention")
def retention(ctx: JobContext) -> dict:
    """Delete source material after the campaign licence ends (Clip Army Art. 8)."""
    deleted = 0
    with session_scope() as db:
        today = datetime.now(timezone.utc).date()
        for c in db.scalars(select(Campaign).where(Campaign.status == "ended")):
            days = int((c.settings or {}).get("retention_days_after_end", 7))
            end = c.end_date or (c.updated_at.date() if c.updated_at else today)
            if today < end + timedelta(days=days):
                continue
            for s in db.scalars(select(SourceVideo).where(SourceVideo.campaign_id == c.id, SourceVideo.deleted_at.is_(None))):
                if s.storage_key:
                    get_storage().delete(s.storage_key)
                s.deleted_at, s.status, s.storage_key = datetime.now(timezone.utc), "deleted", None
                audit(db, "source.deleted_retention", "source_video", s.id, campaign_id=c.id)
                deleted += 1
    # clean stale work directories
    wd = get_settings().work_dir
    if wd.exists():
        cutoff = datetime.now().timestamp() - 24 * 3600
        for p in wd.iterdir():
            if p.is_dir() and p.stat().st_mtime < cutoff:
                shutil.rmtree(p, ignore_errors=True)
    return {"sources_deleted": deleted}
