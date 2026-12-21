"""Autopilot: per-clip approval gate, slot holding, hand-offs, Clip Army deadline, Telegram bot."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.autopilot import bot, core
from app.autopilot import telegram as tg
from app.db import session_scope
from app.growth import config as gcfg
from app.jobs.queue import JobContext
from app.models import Campaign, Job, Publication, Setting, SocialAccount
from tests.test_growth import AMS, local, make_campaign, make_clip

# A Monday in the future, so slot times stay ahead of the real clock (jobs' run_after uses it).
_today = datetime.now(AMS).date()
MON = _today + timedelta(days=7 - _today.weekday())


def mon(h, mi=0):
    return local(MON.year, MON.month, MON.day, h, mi).astimezone(timezone.utc)


MON_9 = mon(9)


@pytest.fixture
def sent(monkeypatch):
    """Capture Telegram calls instead of hitting the network."""
    out = []
    monkeypatch.setattr(tg, "send_message", lambda text, buttons=None, chat_id=None: out.append((text, buttons)) or {})
    monkeypatch.setattr(tg, "send_video", lambda *a, **k: None)
    monkeypatch.setattr(tg, "answer_callback", lambda *a, **k: None)
    monkeypatch.setattr(tg, "clear_buttons", lambda *a, **k: None)
    monkeypatch.setattr(tg, "configured", lambda: True)
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "telegram_chat_id", "4242")
    return out


def no_explore(db):
    db.merge(Setting(key=gcfg.KEY, value={"exploration_rate": 0}))


def setup_clip(db, modes=None):
    no_explore(db)
    c, s = make_campaign(db)
    c.settings = {"auto_publish": True, "publish_modes": modes or {"tiktok": "draft", "instagram": "direct",
                                                                      "youtube": "package"}}
    for p in ("tiktok", "instagram"):
        db.add(SocialAccount(platform=p, external_id=f"x-{p}", display_name=p, access_token_enc="x"))
    db.flush()
    return c, make_clip(db, c, s)


def jobs(db, type_):
    return list(db.scalars(select(Job).where(Job.type == type_)))


def plan(clip_id, now=MON_9, platforms=("tiktok", "instagram", "youtube")):
    with session_scope() as db:
        orig = core.now_utc
        core.now_utc = lambda: now
        try:
            from app.growth import scheduler as sched

            real = sched.reserve
            sched.reserve = lambda *a, **k: real(*a, **{**k, "now": k.get("now") or now})
            try:
                return [(p.platform, p.status, p.scheduled_for) for p in core.plan_clip(db, clip_id, list(platforms))]
            finally:
                sched.reserve = real
        finally:
            core.now_utc = orig


def test_modes_default_and_legacy():
    assert core.modes_for(Campaign(settings={})) == core.DEFAULT_MODES
    assert core.modes_for(Campaign(settings={"publish_mode": "private"})) == core.DEFAULT_MODES  # old default ignored
    assert set(core.modes_for(Campaign(settings={"publish_mode": "direct"})).values()) == {"direct"}
    # inbox drafts only exist on TikTok
    assert core.modes_for(Campaign(settings={"publish_modes": {"youtube": "draft"}}))["youtube"] == "package"


def test_plan_holds_slots_and_waits_for_approval():
    with session_scope() as db:
        c, clip = setup_clip(db)
        cid = clip.id
    planned = plan(cid)
    assert {p for p, *_ in planned} == {"tiktok", "instagram", "youtube"}
    assert all(st == "awaiting_approval" for _, st, _ in planned)
    times = {p: at.astimezone(AMS).strftime("%a %H:%M") for p, _, at in planned}
    assert times == {"tiktok": "Mon 12:30", "instagram": "Mon 19:00", "youtube": "Mon 17:30"}
    with session_scope() as db:
        assert jobs(db, "publish.start") == [] and jobs(db, "publish.handoff") == []  # nothing goes out
        assert len(jobs(db, "autopilot.approval_request")) == 1
        # held slots count as taken: the next clip gets the next TikTok slot
        s = db.scalar(select(Campaign)).id
    with session_scope() as db:
        from app.models import SourceVideo

        c2 = db.get(Campaign, s)
        clip2 = make_clip(db, c2, db.scalar(select(SourceVideo)))
        cid2 = clip2.id
    planned2 = dict((p, at) for p, _, at in plan(cid2, platforms=("tiktok",)))
    assert planned2["tiktok"].astimezone(AMS).strftime("%a %H:%M") == "Mon 19:30"


def test_approve_queues_publish_and_handoff_at_slot():
    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid)
    with session_scope() as db:
        pubs = core.approve(db, cid, actor="user", now=MON_9)
        assert {p.status for p in pubs} == {"scheduled"}
    with session_scope() as db:
        starts = jobs(db, "publish.start")
        assert {j.payload["platform"] for j in starts} == {"tiktok", "instagram"}
        assert {j.payload["mode"] for j in starts} == {"draft", "direct"}
        handoffs = jobs(db, "publish.handoff")
        assert len(handoffs) == 1
        yt = db.get(Publication, handoffs[0].payload["publication_id"])
        assert yt.platform == "youtube" and yt.mode == "package"
        # delayed until the slot (run_after is relative to the real clock, so only check it's in the future)
        assert all(j.run_after > j.created_at for j in starts + handoffs)


def test_unapproved_slot_expires_and_approval_picks_a_new_slot():
    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid, platforms=("tiktok",))
    later = mon(13, 0)  # 12:30 slot passed
    with session_scope() as db:
        assert core.sweep(db, now=later)["expired"] == 1
    with session_scope() as db:
        assert db.scalar(select(Publication)).status == "expired"
        from app.growth import scheduler as sched

        real = sched.reserve
        sched.reserve = lambda *a, **k: real(*a, **{**k, "now": later})
        try:
            pubs = core.approve(db, cid, actor="user", now=later)
        finally:
            sched.reserve = real
        assert pubs[0].status == "scheduled"
        assert pubs[0].scheduled_for.astimezone(AMS).strftime("%a %H:%M") == "Mon 19:30"


def test_reject_cancels_everything():
    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid)
    with session_scope() as db:
        assert core.reject(db, cid, actor="user", note="saai") == 3
    with session_scope() as db:
        assert {p.status for p in db.scalars(select(Publication))} == {"cancelled"}
        assert core.plan_clip(db, cid, ["tiktok"]) == []  # never re-planned


def test_publish_start_refuses_unapproved_clip(monkeypatch):
    from app.jobs import handlers
    from app.jobs.queue import BlockedError

    with session_scope() as db:
        _, clip = setup_clip(db)
        acc = db.scalar(select(SocialAccount).where(SocialAccount.platform == "tiktok"))
        cid, aid = clip.id, acc.id
    monkeypatch.setattr(handlers, "run_compliance", lambda *a, **k: {"tiktok": []})
    monkeypatch.setattr(handlers, "latest_rulebook", lambda *a, **k: None)
    with pytest.raises(BlockedError, match="user_approval"):
        handlers.publish_start(JobContext(job_id="j1", worker_id="w", campaign_id=None, attempt=1, payload={
            "clip_id": cid, "platform": "tiktok", "account_id": aid, "mode": "draft"}))


def test_approval_reminder_and_request_message(sent):
    from app.autopilot import jobs as apj

    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid, platforms=("tiktok",))
    apj.approval_request(JobContext(job_id="j", worker_id="w", campaign_id=None, attempt=1, payload={"clip_id": cid}))
    text, buttons = sent[-1]
    assert "Gepland" in text and f"ma {MON:%d-%m} 12:30" in text and f"Ref: C-{cid}" in text
    assert buttons[0][0] == ("✅ Goedkeuren", f"ok:{cid}")
    with session_scope() as db:
        r = core.sweep(db, now=mon(11, 45))
        assert r["approval_reminders"] == 1
        assert core.sweep(db, now=mon(11, 50))["approval_reminders"] == 0


def test_manual_post_starts_clip_army_window_and_reminders(sent):
    from app.autopilot import jobs as apj

    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid, platforms=("youtube",))
    with session_scope() as db:
        core.approve(db, cid, actor="user", now=MON_9)
        pub = db.scalar(select(Publication))
        pub.status = "package_ready"
        posted = mon(17, 35)
        core.register_manual_post(db, pub, "https://youtube.com/shorts/abcdef123", posted_at=posted)
        assert pub.submission_deadline == posted + timedelta(hours=3) and pub.external_id == "abcdef123"
        pid = pub.id
    with session_scope() as db:
        assert len(jobs(db, "autopilot.alert")) == 1
    apj.alert(JobContext(job_id="j", worker_id="w", campaign_id=None, attempt=1, payload={"kind": "live", "publication_id": pid}))
    text, buttons = sent[-1]
    assert "Live op YouTube Shorts" in text and f"ma {MON:%d-%m} 20:35" in text
    assert ("✅ Ingediend", f"sub:{pid}") in buttons[1]
    with session_scope() as db:
        assert core.sweep(db, now=posted + timedelta(hours=2, minutes=10))["submit_reminders"] == 1
        assert core.sweep(db, now=posted + timedelta(hours=3, minutes=1))["missed"] == 1
        core.mark_submitted(db, pid, actor="user")
        assert db.get(Publication, pid).submitted_at is not None


def test_bot_only_obeys_configured_chat(sent):
    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid, platforms=("tiktok",))
    stranger = {"update_id": 1, "callback_query": {"id": "q", "data": f"ok:{cid}",
                                                   "message": {"message_id": 5, "chat": {"id": 999}}}}
    assert bot.handle_update(stranger) == "unauthorised callback"
    with session_scope() as db:
        assert db.scalar(select(Publication)).status == "awaiting_approval"
    assert bot.handle_update({"update_id": 2, "message": {"chat": {"id": 999}, "text": "/start"}}) == "chat id sent"
    assert "999" in sent[-1][0]


def test_bot_approves_and_takes_post_link(sent):
    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid, platforms=("tiktok",))
    r = bot.handle_update({"update_id": 3, "callback_query": {"id": "q", "data": f"ok:{cid}",
                                                              "message": {"message_id": 6, "chat": {"id": 4242}}}})
    assert r == f"ok:{cid}"
    with session_scope() as db:
        pub = db.scalar(select(Publication))
        assert pub.status == "scheduled"
        pub.status = "draft_ready"
        pid = pub.id
    reply = {"update_id": 4, "message": {"chat": {"id": 4242}, "text": "https://www.tiktok.com/@imperiumtycoon/video/7451",
                                         "reply_to_message": {"text": f"Concept staat klaar\nRef: P-{pid}"}}}
    assert bot.handle_update(reply) == f"link:{pid}"
    with session_scope() as db:
        pub = db.get(Publication, pid)
        assert pub.status == "published" and pub.external_id == "7451" and pub.submission_deadline


def test_api_approvals_flow():
    from app.main import app

    with session_scope() as db:
        _, clip = setup_clip(db)
        cid = clip.id
    plan(cid, now=core.now_utc(), platforms=("instagram",))
    with TestClient(app) as client:
        cards = client.get("/api/autopilot/approvals").json()
        assert [c["id"] for c in cards] == [cid] and cards[0]["publications"][0]["status"] == "awaiting_approval"
        r = client.post(f"/api/clips/{cid}/approve")
        assert r.status_code == 200 and r.json()["planned"][0]["status"] == "scheduled"
        assert client.get("/api/autopilot/approvals").json() == []
        st = client.get("/api/autopilot/status").json()
        assert st["supply"]["instagram"]["planned"] == 1
        assert client.post("/api/clips/nope/approve").status_code == 404
