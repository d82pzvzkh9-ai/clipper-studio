"""Durable Postgres-backed job queue.

* `FOR UPDATE SKIP LOCKED` lets several workers claim jobs safely.
* Every claim takes a lease (`locked_until`). A worker that crashes simply lets the
  lease expire; the job is then reclaimed and resumed (handlers are idempotent).
* `idempotency_key` is unique, so enqueueing the same work twice is a no-op.
* Failures retry with exponential backoff; after `max_attempts` the job becomes
  `dead` and the user is notified. Jobs are never silently discarded.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import session_scope
from app.events import log, notify
from app.models import Job


class PermanentError(Exception):
    """Do not retry: input is invalid or a rule forbids the action."""


class BlockedError(Exception):
    """Work cannot continue until a human acts (missing rule, budget, credentials)."""


class RetryLater(Exception):
    """Not a failure: the job is waiting on something external (e.g. platform processing)."""

    def __init__(self, seconds: float = 30, note: str | None = None):
        super().__init__(note or "retry later")
        self.seconds = seconds
        self.note = note


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(
    db: Session,
    type: str,
    payload: dict | None = None,
    *,
    idempotency_key: str | None = None,
    campaign_id: str | None = None,
    priority: int = 100,
    delay_seconds: float = 0,
    max_attempts: int = 4,
    requeue_finished: bool = False,
) -> Job:
    """Create a job unless one with the same idempotency key already exists."""
    if idempotency_key:
        existing = db.scalar(select(Job).where(Job.idempotency_key == idempotency_key))
        if existing:
            if requeue_finished and existing.status in {"dead", "cancelled", "blocked", "succeeded"}:
                existing.status = "queued"
                existing.attempts = 0
                existing.run_after = utcnow() + timedelta(seconds=delay_seconds)
                existing.last_error = None
                existing.payload = payload or existing.payload
            return existing
    job = Job(
        type=type,
        payload=payload or {},
        idempotency_key=idempotency_key,
        campaign_id=campaign_id,
        priority=priority,
        max_attempts=max_attempts,
        run_after=utcnow() + timedelta(seconds=delay_seconds),
    )
    db.add(job)
    db.flush()
    return job


CLAIM_SQL = text(
    """
    UPDATE jobs SET status = 'running', locked_by = :worker, locked_until = :lease,
                    attempts = attempts + 1, updated_at = :now
    WHERE id = (
        SELECT id FROM jobs
        WHERE (status IN ('queued', 'failed') AND run_after <= :now)
           OR (status = 'running' AND locked_until < :now)
        ORDER BY priority ASC, run_after ASC
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id
    """
)


def claim(worker_id: str, types: list[str] | None = None) -> str | None:
    now = utcnow()
    lease = now + timedelta(seconds=get_settings().job_lease_seconds)
    with session_scope() as db:
        row = db.execute(CLAIM_SQL, {"worker": worker_id, "lease": lease, "now": now}).first()
        return row[0] if row else None


@dataclass
class JobContext:
    job_id: str
    worker_id: str
    payload: dict
    campaign_id: str | None
    attempt: int

    def progress(self, fraction: float, note: str | None = None) -> None:
        """Report progress and extend the lease (heartbeat)."""
        with session_scope() as db:
            job = db.get(Job, self.job_id)
            if job:
                job.progress = max(0.0, min(1.0, fraction))
                job.progress_note = note
                job.locked_until = utcnow() + timedelta(seconds=get_settings().job_lease_seconds)

    def log(self, message: str, level: str = "info", **data) -> None:
        with session_scope() as db:
            log(db, level, message, job_id=self.job_id, campaign_id=self.campaign_id, **data)


Handler = Callable[[JobContext], dict | None]
HANDLERS: dict[str, Handler] = {}


def handler(job_type: str):
    def deco(fn: Handler) -> Handler:
        HANDLERS[job_type] = fn
        return fn

    return deco


def backoff_seconds(attempt: int) -> float:
    return min(30 * (2 ** (attempt - 1)), 3600)


def run_job(job_id: str, worker_id: str) -> str:
    """Execute one claimed job. Returns final status."""
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        ctx = JobContext(job.id, worker_id, dict(job.payload or {}), job.campaign_id, job.attempts)
        fn = HANDLERS.get(job.type)
        job_type, attempts, max_attempts = job.type, job.attempts, job.max_attempts

    status = "succeeded"
    result: dict | None = None
    error: str | None = None
    delay = 0.0
    try:
        if fn is None:
            raise PermanentError(f"No handler registered for job type '{job_type}'")
        result = fn(ctx) or {}
    except RetryLater as e:
        status, delay, error = "queued", e.seconds, e.note
    except BlockedError as e:
        status, error = "blocked", str(e)
    except PermanentError as e:
        status, error = "dead", str(e)
    except Exception as e:  # noqa: BLE001 - every failure must be recorded
        error = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=6)}"
        if attempts >= max_attempts:
            status = "dead"
        else:
            status, delay = "failed", backoff_seconds(attempts)

    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.status = status
        job.locked_by = None
        job.locked_until = None
        job.last_error = error
        if status == "queued":
            # waiting is not an attempt
            job.attempts = max(0, job.attempts - 1)
            job.progress_note = error
        if status in {"queued", "failed"}:
            job.run_after = utcnow() + timedelta(seconds=delay)
        if status == "succeeded":
            job.result = result or {}
            job.progress = 1.0
            job.finished_at = utcnow()
        if status in {"dead", "blocked"}:
            job.finished_at = utcnow()
            short = (error or "").splitlines()[0][:300] if error else ""
            notify(db, "error" if status == "dead" else "warning",
                   f"Job {job_type} {'failed permanently' if status == 'dead' else 'is blocked'}",
                   short, campaign_id=job.campaign_id, link=f"/jobs/{job.id}")
        if error and status in {"failed", "dead", "blocked"}:
            log(db, "error" if status != "blocked" else "warning", f"{job_type}: {error.splitlines()[0][:500]}",
                job_id=job.id, campaign_id=job.campaign_id)
    return status


def retry_job(db: Session, job: Job) -> None:
    job.status = "queued"
    job.attempts = 0
    job.run_after = utcnow()
    job.last_error = None
    job.finished_at = None


def cancel_job(db: Session, job: Job) -> None:
    if job.status in {"queued", "failed", "blocked"}:
        job.status = "cancelled"
        job.finished_at = utcnow()
