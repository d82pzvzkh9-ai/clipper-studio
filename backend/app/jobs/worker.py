"""Worker process: `python -m app.jobs.worker`.

Runs `WORKER_CONCURRENCY` threads, each claiming and executing jobs. Scheduled
maintenance (rule refresh, metrics polling, retention) is enqueued periodically
with idempotency keys so several workers never duplicate it.
"""

import logging
import os
import signal
import socket
import threading
import time
from datetime import datetime, timezone

from app.config import get_settings
from app.db import session_scope
from app.jobs.queue import claim, enqueue, run_job

log = logging.getLogger("clipper.worker")
_stop = threading.Event()


def _loop(worker_id: str) -> None:
    interval = get_settings().job_poll_interval
    while not _stop.is_set():
        try:
            job_id = claim(worker_id)
        except Exception:  # database hiccup: back off and retry
            log.exception("claim failed")
            _stop.wait(5)
            continue
        if not job_id:
            _stop.wait(interval)
            continue
        status = run_job(job_id, worker_id)
        log.info("job %s -> %s", job_id, status)


def schedule_periodic() -> None:
    """Enqueue periodic jobs; the hourly bucket in the key makes this idempotent."""
    hour = datetime.now(timezone.utc).strftime("%Y%m%d%H")
    day = hour[:8]
    with session_scope() as db:
        enqueue(db, "maintenance.metrics_poll", idempotency_key=f"metrics:{hour}", priority=200)
        enqueue(db, "maintenance.publication_status", idempotency_key=f"pubstatus:{hour}", priority=150)
        enqueue(db, "maintenance.rules_refresh", idempotency_key=f"rules:{day}", priority=200)
        enqueue(db, "maintenance.retention", idempotency_key=f"retention:{day}", priority=250)
        enqueue(db, "maintenance.growth_analyze", idempotency_key=f"growth:{day}", priority=250)
        now = datetime.now(timezone.utc)
        enqueue(db, "autopilot.sweep", idempotency_key=f"autopilot:{hour}{now.minute // 5:02d}", priority=50)
        if now.hour >= 7:  # morning check, ~08:00 Amsterdam
            enqueue(db, "autopilot.supply_check", idempotency_key=f"supply:{day}", priority=200)


def main() -> None:
    import app.jobs.handlers  # noqa: F401  (registers handlers)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    n = get_settings().worker_concurrency
    base = f"{socket.gethostname()}:{os.getpid()}"
    signal.signal(signal.SIGTERM, lambda *_: _stop.set())
    signal.signal(signal.SIGINT, lambda *_: _stop.set())
    threads = [threading.Thread(target=_loop, args=(f"{base}:{i}",), daemon=True) for i in range(n)]
    for t in threads:
        t.start()
    log.info("worker started with %d threads", n)
    last_sched = 0.0
    while not _stop.is_set():
        if time.time() - last_sched > 240:
            try:
                schedule_periodic()
            except Exception:
                log.exception("scheduling failed")
            last_sched = time.time()
        _stop.wait(5)
    for t in threads:
        t.join(timeout=30)


if __name__ == "__main__":
    main()
