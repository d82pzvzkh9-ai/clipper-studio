from datetime import timedelta

from app.db import session_scope
from app.jobs import queue as q
from app.models import Job, Notification


def _job(type_, **kw):
    with session_scope() as db:
        return q.enqueue(db, type_, {"x": 1}, **kw).id


def test_idempotent_enqueue():
    a = _job("t.ok", idempotency_key="k1")
    b = _job("t.ok", idempotency_key="k1")
    assert a == b


def test_success_and_failure_paths():
    calls = []

    @q.handler("t.ok")
    def ok(ctx):
        calls.append(ctx.payload)
        ctx.progress(0.5, "half")
        return {"done": True}

    @q.handler("t.boom")
    def boom(ctx):
        raise ValueError("nope")

    @q.handler("t.blocked")
    def blocked(ctx):
        raise q.BlockedError("need key")

    @q.handler("t.perm")
    def perm(ctx):
        raise q.PermanentError("bad input")

    ids = {name: _job(name, max_attempts=2) for name in ("t.ok", "t.boom", "t.blocked", "t.perm")}
    for _ in range(4):
        jid = q.claim("w1")
        q.run_job(jid, "w1")
    with session_scope() as db:
        st = {db.get(Job, i).type: db.get(Job, i) for i in ids.values()}
        assert st["t.ok"].status == "succeeded" and st["t.ok"].result == {"done": True}
        assert st["t.boom"].status == "failed" and st["t.boom"].attempts == 1
        assert st["t.blocked"].status == "blocked"
        assert st["t.perm"].status == "dead"
        assert db.query(Notification).count() == 2  # blocked + dead
        # second attempt of boom → dead
        st["t.boom"].run_after = q.utcnow() - timedelta(seconds=1)
    jid = q.claim("w1")
    assert jid == ids["t.boom"]
    assert q.run_job(jid, "w1") == "dead"


def test_expired_lease_is_reclaimed():
    jid = _job("t.ok")
    assert q.claim("crashed-worker") == jid
    assert q.claim("w2") is None  # leased
    with session_scope() as db:
        db.get(Job, jid).locked_until = q.utcnow() - timedelta(seconds=1)
    assert q.claim("w2") == jid


def test_retry_later_does_not_consume_attempts():
    @q.handler("t.wait")
    def wait(ctx):
        raise q.RetryLater(1, "processing")

    jid = _job("t.wait")
    q.run_job(q.claim("w"), "w")
    with session_scope() as db:
        j = db.get(Job, jid)
        assert j.status == "queued" and j.attempts == 0
