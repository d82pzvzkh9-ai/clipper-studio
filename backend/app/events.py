"""Audit trail, structured logs and user notifications."""

import logging

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AuditLog, LogEntry, Notification

logger = logging.getLogger("clipper")


def audit(db: Session, action: str, entity_type: str, entity_id: str, *, actor: str = "system",
          campaign_id: str | None = None, **data) -> None:
    db.add(AuditLog(actor=actor, action=action, entity_type=entity_type, entity_id=entity_id,
                    campaign_id=campaign_id, data=data))


def log(db: Session, level: str, message: str, *, job_id: str | None = None,
        campaign_id: str | None = None, **data) -> None:
    getattr(logger, level if level in {"debug", "info", "warning", "error"} else "info")(message)
    db.add(LogEntry(level=level, message=message, job_id=job_id, campaign_id=campaign_id, data=data))


def notify(db: Session, level: str, title: str, body: str = "", *, campaign_id: str | None = None,
           link: str | None = None) -> None:
    """Store a dashboard notification and, for serious problems, call the webhook (n8n/Slack/...)."""
    db.add(Notification(level=level, title=title, body=body, campaign_id=campaign_id, link=link))
    url = get_settings().notify_webhook_url
    if url and level in {"error", "warning"}:
        try:
            httpx.post(url, json={"level": level, "title": title, "body": body,
                                  "campaign_id": campaign_id, "link": link}, timeout=5)
        except httpx.HTTPError as e:  # never let notification failure break the pipeline
            logger.warning("notify webhook failed: %s", e)
