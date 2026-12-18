"""Autopilot: plan every finished clip into the posting schedule, wait for the user's approval per clip,
then publish (or hand off) at the planned time and track the Clip Army submission deadline.

Hard rule: nothing is posted, handed off or submitted for a clip unless `clip.approval_status == "approved"`,
and only the user can set that (dashboard button or their own Telegram chat).

Per-platform publish modes (campaign setting `publish_modes`):
* direct  - public post through the official API (needs an audited/verified app on TikTok and YouTube)
* draft   - TikTok only: the clip lands in the TikTok inbox, the user taps "post" in the app
* package - the user gets the video and texts on their phone at the planned time and posts it themselves
* private - API upload visible only to the account (testing)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.events import audit, notify
from app.growth import config as gcfg
from app.growth import scheduler as sched
from app.jobs.queue import enqueue
from app.models import Campaign, Clip, Publication, SocialAccount

DEFAULT_MODES = {"tiktok": "draft", "instagram": "direct", "youtube": "package"}
MODES = {"direct", "private", "draft", "package"}
OPEN = ("awaiting_approval", "scheduled", "queued", "expired")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def modes_for(c: Campaign) -> dict[str, str]:
    s = c.settings or {}
    out = dict(DEFAULT_MODES)
    if "publish_modes" not in s and s.get("publish_mode") in MODES - {"private"}:
        out = {p: s["publish_mode"] for p in out}  # legacy single mode (old default "private" is ignored)
    out.update({p: m for p, m in (s.get("publish_modes") or {}).items() if m in MODES})
    # Inbox drafts only exist on TikTok; elsewhere a "draft" is a hand-off to the user's phone
    return {p: ("package" if m == "draft" and p != "tiktok" else m) for p, m in out.items()}


def account_for(db: Session, c: Campaign, platform: str) -> str | None:
    acc_id = ((c.settings or {}).get("accounts") or {}).get(platform)
    if acc_id:
        return acc_id
    acc = db.scalar(select(SocialAccount).where(SocialAccount.platform == platform, SocialAccount.status == "active")
                    .order_by(SocialAccount.created_at))
    return acc.id if acc else None


def _publish_job(db: Session, pub: Publication, campaign_id: str) -> None:
    delay = max(0.0, (aware(pub.scheduled_for) - now_utc()).total_seconds()) if pub.scheduled_for else 0.0
    if pub.mode == "package":
        enqueue(db, "publish.handoff", {"publication_id": pub.id}, campaign_id=campaign_id,
                idempotency_key=f"handoff:{pub.id}", requeue_finished=True, delay_seconds=delay)
    else:
        enqueue(db, "publish.start", {"clip_id": pub.clip_id, "platform": pub.platform,
                                      "account_id": pub.social_account_id, "mode": pub.mode},
                campaign_id=campaign_id, idempotency_key=f"publish:{pub.clip_id}:{pub.platform}:{pub.social_account_id}",
                requeue_finished=True, delay_seconds=delay)


def plan_clip(db: Session, clip_id: str, platforms: list[str]) -> list[Publication]:
    """Reserve a posting slot per platform. Unapproved clips wait in `awaiting_approval` (the slot is held)."""
    clip = db.get(Clip, clip_id)
    c = db.get(Campaign, clip.campaign_id)
    if clip.approval_status == "rejected":
        return []
    modes = modes_for(c)
    planned: list[Publication] = []
    for p in platforms:
        mode = modes.get(p, "package")
        acc_id = None if mode == "package" else account_for(db, c, p)
        if mode != "package" and not acc_id:
            notify(db, "warning", f"Geen {p}-account gekoppeld",
                   f"Koppel {p} onder Publishing, of zet de modus voor {p} op 'package'.", campaign_id=c.id,
                   link="/publishing")
            continue
        pub = sched.reserve(db, clip_id, p, mode=mode, account_id=acc_id)
        if pub is None:
            notify(db, "warning", f"Geen vrij {p}-tijdstip",
                   "De dagelijkse limieten zijn de komende twee weken vol, of de campagne eindigt eerder.",
                   campaign_id=c.id, link=f"/clips/{clip_id}")
            continue
        if pub.status != "scheduled":
            continue  # already in flight or done
        if clip.approval_status == "approved":
            _publish_job(db, pub, c.id)
        else:
            pub.status = "awaiting_approval"
        planned.append(pub)
    if any(p.status == "awaiting_approval" for p in planned):
        enqueue(db, "autopilot.approval_request", {"clip_id": clip_id}, campaign_id=c.id,
                idempotency_key=f"approval:{clip_id}")
        notify(db, "info", "Clip wacht op je goedkeuring", ", ".join(sorted(p.platform for p in planned)),
               campaign_id=c.id, link="/approvals")
    db.flush()
    return planned


def approve(db: Session, clip_id: str, *, actor: str, now: datetime | None = None) -> list[Publication]:
    """The user's yes: confirm held slots (or pick the next free one if the slot passed) and queue publishing."""
    now = now or now_utc()
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise LookupError(clip_id)
    if clip.status != "ready":
        raise ValueError(f"Clip is '{clip.status}', not ready.")
    clip.approval_status, clip.approved_at, clip.approval_note = "approved", now, None
    lead = timedelta(minutes=int(gcfg.get_config(db)["lead_minutes"]))
    out = []
    for pub in db.scalars(select(Publication).where(Publication.clip_id == clip_id,
                                                    Publication.status.in_(("awaiting_approval", "expired")))):
        if pub.scheduled_for is None or aware(pub.scheduled_for) < now + lead:
            pub.status, pub.scheduled_for = "queued", None
            db.flush()
            got = sched.reserve(db, clip_id, pub.platform, mode=pub.mode, account_id=pub.social_account_id, now=now)
            if got is None or got.status != "scheduled":
                pub.status = "expired"
                notify(db, "warning", f"Geen vrij {pub.platform}-tijdstip", "Goedgekeurd, maar er is geen plek meer "
                       "in het schema (limiet of einddatum campagne).", campaign_id=clip.campaign_id)
                continue
        else:
            pub.status = "scheduled"
        _publish_job(db, pub, clip.campaign_id)
        out.append(pub)
    audit(db, "clip.approved", "clip", clip_id, actor=actor, campaign_id=clip.campaign_id,
          planned={p.platform: p.scheduled_for.isoformat() for p in out if p.scheduled_for})
    db.flush()
    return out


def reject(db: Session, clip_id: str, *, actor: str, note: str | None = None) -> int:
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise LookupError(clip_id)
    clip.approval_status, clip.approval_note = "rejected", (note or "")[:500] or None
    n = 0
    for pub in db.scalars(select(Publication).where(Publication.clip_id == clip_id, Publication.status.in_(OPEN))):
        pub.status, pub.error = "cancelled", "Afgewezen door gebruiker"
        n += 1
    audit(db, "clip.rejected", "clip", clip_id, actor=actor, campaign_id=clip.campaign_id, note=note)
    db.flush()
    return n


# ------------------------------------------------------------------ live posts and Clip Army


def start_submission_window(db: Session, pub: Publication) -> None:
    """Called when a post is confirmed live: Clip Army needs the link within `submission_window_h` hours."""
    if pub.submission_deadline or pub.submitted_at:
        return
    hours = float(gcfg.get_config(db)["submission_window_h"])
    live = aware(pub.published_at) or now_utc()
    pub.submission_deadline = live + timedelta(hours=hours)
    clip = db.get(Clip, pub.clip_id)
    enqueue(db, "autopilot.alert", {"kind": "live", "publication_id": pub.id}, campaign_id=clip.campaign_id,
            idempotency_key=f"alert:live:{pub.id}")


def register_manual_post(db: Session, pub: Publication, url: str, *, posted_at: datetime | None = None,
                         external_id: str | None = None, actor: str = "user") -> Publication:
    """The user posted a draft/package themselves and gives us the link."""
    from app.api.routers.growth import external_id_from_url

    if pub.status not in ("package_ready", "scheduled", "draft_ready"):
        raise ValueError(f"Publication is '{pub.status}'.")
    if not url.startswith("https://"):
        raise ValueError("Use the https link of the post.")
    at = aware(posted_at) or now_utc()
    pub.status, pub.url, pub.published_at = "published", url, at.astimezone(timezone.utc)
    pub.external_id = external_id or external_id_from_url(pub.platform, url)
    if pub.social_account_id is None:
        acc = db.scalar(select(SocialAccount).where(SocialAccount.platform == pub.platform,
                                                    SocialAccount.status == "active"))
        pub.social_account_id = acc.id if acc else None
    pub.growth = {**(pub.growth or {}), "manual": True}
    db.get(Clip, pub.clip_id).publication_status = "published"
    audit(db, "publication.marked_posted", "publication", pub.id, actor=actor, url=url)
    start_submission_window(db, pub)
    db.flush()
    return pub


def mark_submitted(db: Session, pub_id: str, *, actor: str) -> Publication:
    pub = db.get(Publication, pub_id)
    if pub is None:
        raise LookupError(pub_id)
    if pub.status != "published":
        raise ValueError("Only live posts can be submitted to Clip Army.")
    if not pub.submitted_at:
        pub.submitted_at = now_utc()
        audit(db, "cliparmy.submitted", "publication", pub_id, actor=actor, url=pub.url,
              late=bool(pub.submission_deadline and pub.submitted_at > aware(pub.submission_deadline)))
    db.flush()
    return pub


# ------------------------------------------------------------------ periodic sweep


def _once(pub: Publication, key: str, now: datetime) -> bool:
    """True the first time `key` is seen for this publication (records it)."""
    if (pub.alerts or {}).get(key):
        return False
    pub.alerts = {**(pub.alerts or {}), key: now.isoformat()}
    return True


def sweep(db: Session, now: datetime | None = None) -> dict:
    """Release slots of clips that were not approved in time and queue reminders. Runs every few minutes."""
    now = now or now_utc()
    out = {"expired": 0, "approval_reminders": 0, "submit_reminders": 0, "missed": 0, "link_reminders": 0}

    for pub in db.scalars(select(Publication).where(Publication.status == "awaiting_approval",
                                                    Publication.scheduled_for.is_not(None))):
        at = aware(pub.scheduled_for)
        if at <= now:
            pub.status = "expired"  # slot goes to another clip; approving later picks a new slot
            out["expired"] += 1
        elif at - now <= timedelta(minutes=60) and _once(pub, "approval_reminder", now):
            enqueue(db, "autopilot.alert", {"kind": "approval_reminder", "publication_id": pub.id},
                    idempotency_key=f"alert:approval_reminder:{pub.id}")
            out["approval_reminders"] += 1

    for pub in db.scalars(select(Publication).where(Publication.status == "published", Publication.submitted_at.is_(None),
                                                    Publication.submission_deadline.is_not(None))):
        dl = aware(pub.submission_deadline)
        if dl <= now:
            if _once(pub, "submit_missed", now):
                enqueue(db, "autopilot.alert", {"kind": "submit_missed", "publication_id": pub.id},
                        idempotency_key=f"alert:submit_missed:{pub.id}")
                out["missed"] += 1
        elif dl - now <= timedelta(minutes=60) and _once(pub, "submit_reminder", now):
            enqueue(db, "autopilot.alert", {"kind": "submit_reminder", "publication_id": pub.id},
                    idempotency_key=f"alert:submit_reminder:{pub.id}")
            out["submit_reminders"] += 1

    for pub in db.scalars(select(Publication).where(Publication.status.in_(("draft_ready", "package_ready")),
                                                    Publication.mode.in_(("draft", "package")))):
        sent = (pub.alerts or {}).get("handoff")
        if sent and now - datetime.fromisoformat(sent) >= timedelta(minutes=45) and _once(pub, "link_reminder", now):
            enqueue(db, "autopilot.alert", {"kind": "link_reminder", "publication_id": pub.id},
                    idempotency_key=f"alert:link_reminder:{pub.id}")
            out["link_reminders"] += 1
    db.flush()
    return out


def supply(db: Session, now: datetime | None = None, days: int = 2) -> dict:
    """Planned posts per platform for the next `days` days versus the configured daily amount."""
    now = now or now_utc()
    cfg = gcfg.get_config(db)
    out = {}
    for p in gcfg.PLATFORMS:
        n = len([1 for _ in db.scalars(select(Publication.id).where(
            Publication.platform == p, Publication.status.in_(("awaiting_approval", "scheduled")),
            Publication.scheduled_for >= now, Publication.scheduled_for < now + timedelta(days=days)))])
        want = int(cfg["platforms"][p]["per_day"]) * days
        out[p] = {"planned": n, "wanted": want, "short": max(0, want - n)}
    return out
