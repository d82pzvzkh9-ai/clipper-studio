from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.config import get_settings
from app.db import get_db
from app.events import audit
from app.jobs.queue import enqueue
from app.models import AnalysisRun, Campaign, SourceVideo, Transcript
from app.services.ingest import IngestError, normalize_download_url
from app.storage import get_storage

router = APIRouter(prefix="/api", tags=["sources"])


@router.get("/sources")
def list_sources(campaign_id: str | None = None, db: Session = Depends(get_db)):
    q = select(SourceVideo).where(SourceVideo.deleted_at.is_(None)).order_by(SourceVideo.created_at.desc())
    if campaign_id:
        q = q.where(SourceVideo.campaign_id == campaign_id)
    return [ser.source(s) for s in db.scalars(q)]


@router.post("/campaigns/{cid}/sources/upload", status_code=201)
async def upload_source(cid: str, file: UploadFile = File(...), approved_source: bool = Form(False),
                        title: str | None = Form(None), db: Session = Depends(get_db)):
    if not db.get(Campaign, cid):
        raise HTTPException(404, "Campaign not found")
    s = SourceVideo(campaign_id=cid, title=title or file.filename or "Upload", origin="upload", approved_source=approved_source)
    db.add(s)
    db.flush()
    work = get_settings().work_dir
    work.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "x.mp4").suffix.lower() or ".mp4"
    if not re.fullmatch(r"\.(mp4|mov|m4v|mkv|webm|avi)", suffix):
        raise HTTPException(400, "Unsupported file type")
    with tempfile.NamedTemporaryFile(delete=False, dir=work, suffix=suffix) as tmp:
        shutil.copyfileobj(file.file, tmp, length=1 << 20)
        tmp_path = Path(tmp.name)
    key = f"campaigns/{cid}/uploads/{s.id}{suffix}"
    get_storage().put_file(key, tmp_path)
    tmp_path.unlink(missing_ok=True)
    s.storage_key = key
    audit(db, "source.uploaded", "source_video", s.id, actor="user", campaign_id=cid, approved=approved_source)
    if approved_source:
        enqueue(db, "source.ingest", {"source_id": s.id}, campaign_id=cid, idempotency_key=f"source.ingest:{s.id}")
    db.commit()
    return ser.source(s)


class UrlSource(BaseModel):
    url: str
    title: str | None = None
    approved_source: bool = False


@router.post("/campaigns/{cid}/sources/url", status_code=201)
def add_url_source(cid: str, body: UrlSource, db: Session = Depends(get_db)):
    if not db.get(Campaign, cid):
        raise HTTPException(404, "Campaign not found")
    try:
        normalize_download_url(body.url)
    except IngestError as e:
        raise HTTPException(400, str(e))
    s = SourceVideo(campaign_id=cid, title=body.title or body.url.rsplit("/", 1)[-1][:200], origin="url",
                    origin_url=body.url, approved_source=body.approved_source)
    db.add(s)
    db.flush()
    audit(db, "source.added_url", "source_video", s.id, actor="user", campaign_id=cid, approved=body.approved_source)
    if body.approved_source:
        enqueue(db, "source.ingest", {"source_id": s.id}, campaign_id=cid, idempotency_key=f"source.ingest:{s.id}")
    db.commit()
    return ser.source(s)


class SourcePatch(BaseModel):
    title: str | None = None
    approved_source: bool | None = None


@router.get("/sources/{sid}")
def get_source(sid: str, db: Session = Depends(get_db)):
    s = db.get(SourceVideo, sid)
    if not s:
        raise HTTPException(404)
    run = db.scalar(select(AnalysisRun).where(AnalysisRun.source_video_id == sid).order_by(AnalysisRun.created_at.desc()))
    tr = db.scalar(select(Transcript).where(Transcript.source_video_id == sid))
    return ser.source(s, storage_key=s.storage_key, transcript_provider=tr.provider if tr else None,
                      language=tr.language if tr else None,
                      analysis={"status": run.status, "summary": run.summary, "error": run.error,
                                "scene_cuts": len(run.signals.get("video", {}).get("scene_cuts", [])),
                                "audio_events": len(run.signals.get("audio", {}).get("events", []))} if run else None)


@router.patch("/sources/{sid}")
def patch_source(sid: str, body: SourcePatch, db: Session = Depends(get_db)):
    s = db.get(SourceVideo, sid)
    if not s:
        raise HTTPException(404)
    if body.title is not None:
        s.title = body.title
    if body.approved_source is not None:
        s.approved_source = body.approved_source
        audit(db, "source.approval_changed", "source_video", sid, actor="user", campaign_id=s.campaign_id,
              approved=body.approved_source)
        if body.approved_source and s.status in {"pending", "failed"}:
            enqueue(db, "source.ingest", {"source_id": sid}, campaign_id=s.campaign_id,
                    idempotency_key=f"source.ingest:{sid}", requeue_finished=True)
    db.commit()
    return ser.source(s)


@router.delete("/sources/{sid}", status_code=204)
def delete_source(sid: str, db: Session = Depends(get_db)):
    from datetime import datetime, timezone

    s = db.get(SourceVideo, sid)
    if not s:
        raise HTTPException(404)
    if s.storage_key:
        get_storage().delete(s.storage_key)
    s.storage_key, s.deleted_at, s.status = None, datetime.now(timezone.utc), "deleted"
    audit(db, "source.deleted", "source_video", sid, actor="user", campaign_id=s.campaign_id)
    db.commit()


@router.post("/sources/{sid}/reprocess")
def reprocess(sid: str, stage: str = "analyze", db: Session = Depends(get_db)):
    s = db.get(SourceVideo, sid)
    if not s:
        raise HTTPException(404)
    if stage not in {"ingest", "transcribe", "analyze"}:
        raise HTTPException(400, "stage must be ingest | transcribe | analyze")
    if stage == "transcribe":
        tr = db.scalar(select(Transcript).where(Transcript.source_video_id == sid))
        if tr:
            db.delete(tr)
    if stage == "analyze":
        for run in db.scalars(select(AnalysisRun).where(AnalysisRun.source_video_id == sid)):
            run.signals = {}
    from datetime import datetime, timezone

    job = enqueue(db, f"source.{stage}", {"source_id": sid}, campaign_id=s.campaign_id,
                  idempotency_key=f"source.{stage}:{sid}:{datetime.now(timezone.utc):%Y%m%d%H%M%S}")
    db.commit()
    return {"job_id": job.id}


@router.get("/sources/{sid}/transcript")
def transcript(sid: str, db: Session = Depends(get_db)):
    tr = db.scalar(select(Transcript).where(Transcript.source_video_id == sid))
    if not tr:
        raise HTTPException(404, "No transcript yet")
    return {"provider": tr.provider, "language": tr.language, "text": tr.text, "segments": tr.segments,
            "word_count": len(tr.words)}


@router.get("/sources/{sid}/signals")
def signals(sid: str, db: Session = Depends(get_db)):
    run = db.scalar(select(AnalysisRun).where(AnalysisRun.source_video_id == sid).order_by(AnalysisRun.created_at.desc()))
    if not run:
        raise HTTPException(404, "Not analysed yet")
    a = run.signals.get("audio", {})
    v = run.signals.get("video", {})
    return {"loudness": a.get("rms_db", []), "events": a.get("events", []), "scene_cuts": v.get("scene_cuts", []),
            "faces": [[s["t"], len(s["faces"])] for s in v.get("samples", [])],
            "motion": [[s["t"], s["motion"]] for s in v.get("samples", [])], "summary": run.summary}
