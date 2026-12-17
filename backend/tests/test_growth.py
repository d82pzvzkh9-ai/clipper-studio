"""Growth Engine: scheduler, analytics at fixed ages, statistics, analyst, optimizer and API."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session_scope
from app.growth import analyst, optimizer, stats
from app.growth import analytics as an
from app.growth import config as gcfg
from app.growth import scheduler as sched
from app.growth.hooks import normalise
from app.models import Campaign, Clip, GrowthDecision, MetricSnapshot, Moment, Publication, SourceVideo

AMS = ZoneInfo("Europe/Amsterdam")


def cfg(**over):
    return gcfg.validate(gcfg._merge(gcfg.DEFAULTS, over))


def local(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=AMS)


# ------------------------------------------------------------------ config


def test_config_defaults_and_validation():
    c = cfg()
    assert c["timezone"] == "Europe/Amsterdam"
    assert c["platforms"]["tiktok"]["schedule"]["mon"] == ["12:30", "19:30"]
    with pytest.raises(ValueError):
        cfg(timezone="Mars/Olympus")
    with pytest.raises(ValueError):
        cfg(platforms={"tiktok": {"per_day": 5, "max_per_day": 3}})
    with pytest.raises(ValueError):
        cfg(platforms={"tiktok": {"schedule": {"mon": ["25:00"]}}})


def test_window_of():
    assert gcfg.window_of(12) == "lunch"
    assert gcfg.window_of(19) == "evening"
    assert gcfg.window_of(3) == "night"


# ------------------------------------------------------------------ scheduler


def test_first_slot_is_next_schedule_time_in_local_time():
    now = local(2026, 12, 21, 9, 0).astimezone(timezone.utc)  # Monday 09:00 Amsterdam
    s = sched.find_slot(cfg(), "tiktok", [], now)
    assert s.local.strftime("%a %H:%M") == "Mon 12:30"
    assert s.at.hour == 11  # CET = UTC+1


def test_daily_cap_and_gap_push_to_next_slot():
    c = cfg()
    now = local(2026, 12, 21, 9, 0).astimezone(timezone.utc)
    taken = [local(2026, 12, 21, 12, 30).astimezone(timezone.utc)]
    s = sched.find_slot(c, "tiktok", taken, now)
    assert s.local.strftime("%a %H:%M") == "Mon 19:30"
    taken.append(s.at)
    s2 = sched.find_slot(c, "tiktok", taken, now)
    assert s2.local.strftime("%a %H:%M") == "Tue 12:30"  # per_day = 2 reached on Monday


def test_min_gap_blocks_close_slot():
    c = cfg(platforms={"tiktok": {"schedule": {d: ["12:30", "14:00"] for d in gcfg.DAYS}}})
    now = local(2026, 12, 21, 9, 0).astimezone(timezone.utc)
    taken = [local(2026, 12, 21, 12, 30).astimezone(timezone.utc)]
    s = sched.find_slot(c, "tiktok", taken, now)
    assert s.local.strftime("%a %H:%M") == "Tue 12:30"  # 14:00 is within the 3 h gap


def test_submission_window_limits_latest_post():
    # availability ends 21:00, Clip Army needs 3 h → nothing after 18:00
    c = cfg(availability={"start": "08:00", "end": "21:00"})
    now = local(2026, 12, 21, 13, 0).astimezone(timezone.utc)
    s = sched.find_slot(c, "tiktok", [], now)
    assert s.local.strftime("%a %H:%M") == "Tue 12:30"  # Monday 19:30 is too late to submit


def test_dst_is_handled():
    now = local(2027, 3, 27, 9, 0).astimezone(timezone.utc)  # Saturday before the clocks go forward
    c = cfg(platforms={"instagram": {"per_day": 1}})
    s1 = sched.find_slot(c, "instagram", [], now)
    s2 = sched.find_slot(c, "instagram", [s1.at], now)
    assert s1.local.strftime("%a %H:%M") == "Sat 11:30" and s1.at.hour == 10  # CET
    assert s2.local.strftime("%a %H:%M") == "Sun 20:00" and s2.at.hour == 18  # CEST


def test_campaign_end_date_stops_scheduling():
    now = local(2026, 12, 21, 21, 0).astimezone(timezone.utc)
    assert sched.find_slot(cfg(), "tiktok", [], now, end_date=date(2026, 12, 21)) is None


def test_exploration_stays_within_availability():
    c = cfg()
    now = local(2026, 12, 21, 7, 0).astimezone(timezone.utc)
    rng = np.random.default_rng(1)
    earliest, latest = sched._bounds(c)
    for _ in range(30):
        s = sched.find_slot(c, "youtube", [], now, explore=True, rng=rng)
        assert s.explore
        assert earliest <= s.local.time() <= latest


def test_exploration_rate_is_roughly_respected():
    c = cfg()
    share = np.mean([sched.should_explore(c, f"clip{i}:tiktok") for i in range(2000)])
    assert 0.17 < share < 0.23


# ------------------------------------------------------------------ data helpers


def make_campaign(db, name="Camp", end=None):
    c = Campaign(name=name, status="running", end_date=end)
    db.add(c)
    db.flush()
    s = SourceVideo(campaign_id=c.id, title="src", approved_source=True, status="analyzed")
    db.add(s)
    db.flush()
    return c, s


def make_clip(db, c, s, *, hook="bold_claim", dur=30.0, overall=7.0, category="story"):
    m = Moment(campaign_id=c.id, source_video_id=s.id, start=0, end=dur, title=f"{hook} clip", category=category,
               transcript="t", description="d", reason="r", hook="h", hook_type=hook, scores={}, overall=overall,
               status="selected")
    db.add(m)
    db.flush()
    cl = Clip(campaign_id=c.id, source_video_id=s.id, moment_id=m.id, start=0, end=dur, status="ready")
    db.add(cl)
    db.flush()
    return cl


def publish(db, clip, platform, at, views, *, shares=None, completion=None, hours=72, extra=None):
    p = Publication(clip_id=clip.id, platform=platform, idempotency_key=f"{clip.id}:{platform}:x", status="published",
                    published_at=at, mode="direct")
    db.add(p)
    db.flush()
    db.add(MetricSnapshot(publication_id=p.id, captured_at=at + timedelta(hours=hours), views=views,
                          shares=shares, completion_rate=completion, extra=extra or {}))
    return p


# ------------------------------------------------------------------ analytics


def test_metrics_at_fixed_age():
    at = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    snaps = [MetricSnapshot(captured_at=at + timedelta(hours=h), views=v, extra={})
             for h, v in [(20, 100), (25, 120), (70, 400), (170, 900)]]
    assert an.metrics_at(snaps, at, 24)["views"] == 120
    assert an.metrics_at(snaps, at, 72)["views"] == 400
    assert an.metrics_at(snaps, at, 168)["views"] == 900
    assert an.metrics_at(snaps, at, None)["views"] == 900
    assert "views" not in an.metrics_at(snaps[:1], at, 168)


def test_rows_score_and_young_posts_are_pending():
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    with session_scope() as db:
        c, s = make_campaign(db)
        for i, v in enumerate([100, 1000, 10000]):
            publish(db, make_clip(db, c, s), "tiktok", now - timedelta(days=5 + i), v, shares=v // 100)
        young = make_clip(db, c, s)
        publish(db, young, "tiktok", now - timedelta(hours=10), 50, hours=5)
    with session_scope() as db:
        rs = an.rows(db, now=now)
    scored = sorted([r for r in rs if r["growth_score"] is not None], key=lambda r: r["growth_score"])
    assert len(scored) == 3
    assert [r["primary"]["views"] for r in scored] == [100, 1000, 10000]
    pending = [r for r in rs if r["growth_score"] is None]
    assert len(pending) == 1 and pending[0]["primary"] is None


def test_window_is_computed_in_local_time():
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    with session_scope() as db:
        c, s = make_campaign(db)
        publish(db, make_clip(db, c, s), "instagram", local(2026, 12, 14, 19, 30).astimezone(timezone.utc), 500)
    with session_scope() as db:
        (r,) = an.rows(db, now=now)
    assert r["window"] == "evening" and r["weekday"] == "mon" and r["local_hour"] == 19


# ------------------------------------------------------------------ statistics


def test_arm_stats_prefers_the_better_arm():
    rng = np.random.default_rng(0)
    groups = {"a": list(rng.normal(0.8, 0.5, 20)), "b": list(rng.normal(-0.2, 0.5, 20))}
    res = stats.arm_stats(groups)
    assert res[0]["arm"] == "a" and res[0]["p_best"] > 0.95
    assert stats.confidence_label(res[0]["n"], res[0]["p_best"]) == "confident"


def test_single_great_clip_is_not_confident():
    res = stats.arm_stats({"a": [3.0], "b": [0.0, 0.1, -0.1, 0.05]})
    top = next(r for r in res if r["arm"] == "a")
    assert stats.confidence_label(top["n"], top["p_best"]) == "not enough data"


def test_clips_needed_matches_testing_plan():
    assert stats.clips_needed(0.8) == 25
    assert stats.clips_needed(0.5) == 63


def test_hook_normalise():
    assert normalise("Bold-Claim") == "bold_claim"
    assert normalise("made up") == "other"


# ------------------------------------------------------------------ analyst + optimizer


def seed_hooks(now, n=12):
    rng = np.random.default_rng(3)
    with session_scope() as db:
        c, s = make_campaign(db)
        for i in range(n):
            for hook, base in (("contrarian", 4000), ("question", 600)):
                v = int(base * float(np.exp(rng.normal(0, 0.3))))
                at = local(2026, 11, 1 + i, 12, 30).astimezone(timezone.utc)
                publish(db, make_clip(db, c, s, hook=hook), "tiktok", at, v, shares=v // 50)


def test_analyst_reports_and_optimizer_learns_hook_priors():
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    seed_hooks(now)
    with session_scope() as db:
        res = optimizer.run(db, now=now)
        rep = analyst.latest(db)
        pri = optimizer.get_priors(db)
    assert res["scored"] == 24
    hook_exp = next(e for e in rep["experiments"] if e["platform"] == "tiktok" and e["feature"] == "hook_type")
    assert hook_exp["arms"][0]["arm"] == "contrarian" and hook_exp["arms"][0]["confidence"] == "confident"
    assert any("contrarian" in r for r in rep["recommendations"])
    assert pri["hook_bonus"]["contrarian"] > 0 > pri["hook_bonus"]["question"]
    assert abs(pri["hook_bonus"]["contrarian"]) <= optimizer.MAX_HOOK_BONUS
    assert "contrarian" in optimizer.prompt_hint(SessionShim(pri))


class SessionShim:
    """Minimal stand-in so prompt_hint can read priors without a DB."""

    def __init__(self, priors):
        self.priors = priors

    def get(self, _model, _key):
        return type("Row", (), {"value": self.priors})()


def test_weak_hook_flagged_from_manual_viewed_rate():
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    with session_scope() as db:
        c, s = make_campaign(db)
        publish(db, make_clip(db, c, s, hook="question"), "youtube", now - timedelta(days=10), 300, hours=168,
                extra={"viewed_rate": 0.42})
    with session_scope() as db:
        rep = analyst.report(db, now=now)
    assert rep["weak_spots"][0]["problem"] == "weak hook"


def test_schedule_proposal_and_apply():
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    rng = np.random.default_rng(5)
    with session_scope() as db:
        c, s = make_campaign(db)
        for i in range(16):
            for hour, base in ((12, 300), (20, 3000)):  # scheduled lunch window loses to evening
                at = local(2026, 11, 1 + i, hour, 30).astimezone(timezone.utc)
                v = int(base * float(np.exp(rng.normal(0, 0.3))))
                publish(db, make_clip(db, c, s), "tiktok", at, v)
    with session_scope() as db:
        optimizer.run(db, now=now)
        d = db.scalars(select(GrowthDecision)).one()
        db.expunge(d)
    assert d is not None and d.platform == "tiktok" and d.change["from_window"] == "lunch"
    with session_scope() as db:
        dec = db.get(GrowthDecision, d.id)
        optimizer.apply(db, dec)
    with session_scope() as db:
        new = gcfg.get_config(db)["platforms"]["tiktok"]["schedule"]
        assert all(gcfg.window_of(gcfg.hhmm(t)[0]) != "lunch" for ts in new.values() for t in ts)
        assert db.get(GrowthDecision, d.id).status == "applied"


# ------------------------------------------------------------------ API


@pytest.fixture
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_api_config_schedule_and_manual_flow(client):
    r = client.put("/api/growth/config", json={"platforms": {"instagram": {"per_day": 2}}})
    assert r.status_code == 200 and r.json()["config"]["platforms"]["instagram"]["per_day"] == 2
    assert client.put("/api/growth/config", json={"timezone": "Nowhere/Land"}).status_code == 422

    with session_scope() as db:
        c, s = make_campaign(db)
        clip = make_clip(db, c, s)
        clip_id = clip.id
    r = client.post(f"/api/clips/{clip_id}/publish", json={"platform": "tiktok", "mode": "package", "when": "auto"})
    assert r.status_code == 200, r.text
    assert r.json()["scheduled_for"]

    plan = client.get("/api/growth/schedule").json()
    assert plan["timezone"] == "Europe/Amsterdam"
    scheduled = plan["platforms"]["tiktok"]["scheduled"]
    assert len(scheduled) == 1 and scheduled[0]["clip_id"] == clip_id
    pid = scheduled[0]["publication_id"]

    r = client.post(f"/api/growth/publications/{pid}/posted",
                    json={"url": "https://www.tiktok.com/@clipkoning/video/7450000000000000000"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published" and r.json()["external_id"] == "7450000000000000000"

    r = client.post(f"/api/growth/publications/{pid}/metrics", json={"views": 1200, "completion_rate": 0.41})
    assert r.status_code == 200
    assert client.post(f"/api/growth/publications/{pid}/metrics", json={}).status_code == 422

    a = client.get("/api/growth/analytics").json()
    assert a["rows"][0]["latest"]["views"] == 1200 and a["rows"][0]["manual"] is True

    r = client.post("/api/growth/analyze")
    assert r.status_code == 200 and r.json()["posts"] == 1
    assert client.get("/api/growth/insights").json()["report"]["posts"] == 1


def test_reserve_respects_cap_across_clips():
    now = local(2026, 12, 21, 9, 0).astimezone(timezone.utc)
    with session_scope() as db:
        c, s = make_campaign(db)
        clips = [make_clip(db, c, s).id for _ in range(3)]
    with session_scope() as db:
        db.merge(gcfg.Setting(key=gcfg.KEY, value={"exploration_rate": 0}))
    with session_scope() as db:
        pubs = [sched.reserve(db, cid, "tiktok", mode="package", account_id=None, now=now) for cid in clips]
        times = [p.scheduled_for.astimezone(AMS).strftime("%a %H:%M") for p in pubs]
    assert times == ["Mon 12:30", "Mon 19:30", "Tue 12:30"]
