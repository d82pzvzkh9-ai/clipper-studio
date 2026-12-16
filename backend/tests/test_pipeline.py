"""End-to-end pipeline test with real FFmpeg/queue/DB and fake AI + reference transcript."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session_scope
from app.jobs import queue as q
from app.models import Caption, Clip, ComplianceReport, Job, Moment, Publication, QCReport
from tests import fakes
from tests.conftest import reference_transcript


@pytest.fixture
def client(monkeypatch, speech_video):
    import app.ai.claude as claude
    import app.jobs.handlers as h

    monkeypatch.setattr(claude, "structured", fakes.fake_structured)
    # handlers import transcribe by name
    def fake_transcribe(video, work, **kw):
        if video.stat().st_size != speech_video.stat().st_size:
            raise RuntimeError("re-transcription unavailable in tests")  # QC degrades to a warning
        return reference_transcript(speech_video), 0.0

    monkeypatch.setattr(h, "transcribe", fake_transcribe)
    from app.main import app

    with TestClient(app) as c:
        yield c


def drain(max_jobs=60):
    statuses = []
    for _ in range(max_jobs):
        jid = q.claim("test-worker")
        if not jid:
            # run delayed jobs immediately
            with session_scope() as db:
                pending = db.scalars(select(Job).where(Job.status.in_(["queued", "failed"]))).all()
                if not pending:
                    break
                for j in pending:
                    j.run_after = q.utcnow()
            continue
        statuses.append((jid, q.run_job(jid, "test-worker")))
    return statuses


def test_full_campaign_flow(client, speech_video):
    r = client.post("/api/campaigns", json={"name": "Sportpoeder"})
    cid = r.json()["id"]
    # 1. briefing → rulebook
    r = client.post(f"/api/campaigns/{cid}/rule-sources", json={"kind": "briefing", "content": fakes.BRIEFING})
    assert r.status_code == 201
    drain()
    camp = client.get(f"/api/campaigns/{cid}").json()
    assert camp["rulebook"]["status"] == "valid", camp["rulebook"]["issues"]
    assert camp["status"] == "ready"
    # 2. source video (approved)
    with open(speech_video, "rb") as f:
        r = client.post(f"/api/campaigns/{cid}/sources/upload", files={"file": ("ep1.mp4", f, "video/mp4")},
                        data={"approved_source": "true"})
    assert r.status_code == 201, r.text
    client.post(f"/api/campaigns/{cid}/joined", json={})
    # 3. start
    assert client.post(f"/api/campaigns/{cid}/start").status_code == 200
    results = drain()
    bad = [(j, s) for j, s in results if s not in {"succeeded"}]
    with session_scope() as db:
        errs = [(j.type, j.status, j.last_error) for j in db.scalars(select(Job).where(Job.status != "succeeded"))]
    assert not bad, errs
    with session_scope() as db:
        m = db.scalars(select(Moment)).all()
        assert len(m) == 1 and m[0].status == "selected"
        clip = db.scalars(select(Clip)).one()
        assert clip.status == "ready", clip.failure_reason
        assert clip.compliance_status == "passed"
        assert db.scalars(select(QCReport)).first().passed
        assert {c.platform for c in db.scalars(select(Caption))} == {"tiktok", "instagram"}
        reps = db.scalars(select(ComplianceReport)).all()
        assert all(r.passed for r in reps), [c for r in reps for c in r.checks if not c["passed"]]
        clip_id = clip.id
    # 4. dashboard endpoints
    ov = client.get("/api/overview").json()
    assert ov["clips_generated"] == 1 and ov["videos_analyzed"] == 1
    detail = client.get(f"/api/clips/{clip_id}").json()
    assert detail["renders"][0]["storage_key"].endswith(".mp4")
    media = client.get("/api/media", params={"key": detail["renders"][0]["storage_key"]}, headers={"Range": "bytes=0-99"})
    assert media.status_code == 206 and len(media.content) == 100
    # 5. publishing without an account is refused; package export works
    assert client.post(f"/api/clips/{clip_id}/publish", json={"platform": "tiktok", "mode": "private"}).status_code == 400
    assert client.post(f"/api/clips/{clip_id}/publish", json={"platform": "tiktok", "mode": "package"}).status_code == 200
    drain()
    with session_scope() as db:
        pub = db.scalars(select(Publication)).one()
        assert pub.status == "package_ready" and pub.package_key.endswith(".zip")
    # 6. manual edit triggers re-render + QC again
    r = client.post(f"/api/clips/{clip_id}/edit", json={"layout": "fit", "uppercase": True})
    assert r.status_code == 200
    drain()
    with session_scope() as db:
        assert db.get(Clip, clip_id).status == "ready"
        assert len(db.scalars(select(QCReport)).all()) == 2


def test_blocked_without_briefing(client):
    cid = client.post("/api/campaigns", json={"name": "Empty"}).json()["id"]
    r = client.post(f"/api/campaigns/{cid}/start")
    assert r.status_code == 409


def test_unapproved_source_is_not_processed(client, speech_video):
    cid = client.post("/api/campaigns", json={"name": "X"}).json()["id"]
    with open(speech_video, "rb") as f:
        s = client.post(f"/api/campaigns/{cid}/sources/upload", files={"file": ("a.mp4", f, "video/mp4")}).json()
    assert s["approved_source"] is False
    with session_scope() as db:
        assert db.scalars(select(Job)).all() == []


def test_streaming_urls_rejected(client):
    cid = client.post("/api/campaigns", json={"name": "X"}).json()["id"]
    r = client.post(f"/api/campaigns/{cid}/sources/url", json={"url": "https://www.youtube.com/watch?v=abc"})
    assert r.status_code == 400
