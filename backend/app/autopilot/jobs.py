"""Autopilot job handlers: approval requests, phone hand-offs, live/Clip Army alerts, sweep, supply check."""

from __future__ import annotations

import shutil
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.autopilot import core
from app.autopilot import telegram as tg
from app.config import get_settings
from app.db import session_scope
from app.events import audit, notify
from app.growth import config as gcfg
from app.jobs.queue import BlockedError, JobContext, RetryLater, handler
from app.models import Caption, Clip, ClipRender, Moment, Publication
from app.services.ingest import work_dir_for
from app.storage import materialize

LABEL = {"tiktok": "TikTok", "instagram": "Instagram Reels", "youtube": "YouTube Shorts"}
DAYS_NL = ["ma", "di", "wo", "do", "vr", "za", "zo"]


def local(db, dt: datetime | None) -> str:
    if dt is None:
        return "?"
    t = core.aware(dt).astimezone(ZoneInfo(gcfg.get_config(db)["timezone"]))
    return f"{DAYS_NL[t.weekday()]} {t:%d-%m %H:%M}"


def _clip_title(db, clip: Clip) -> str:
    m = db.get(Moment, clip.moment_id)
    return (m.title if m and m.title else None) or f"Clip {clip.id[:8]}"


def _render_key(db, clip_id: str) -> str | None:
    r = db.scalar(select(ClipRender).where(ClipRender.clip_id == clip_id, ClipRender.status == "done")
                  .order_by(ClipRender.created_at.desc()))
    return r.storage_key if r else None


def _caption(db, clip_id: str, platform: str) -> Caption | None:
    return db.scalar(select(Caption).where(Caption.clip_id == clip_id, Caption.platform == platform))


def _send_with_video(job_id: str, key: str | None, video_caption: str, text: str, buttons) -> None:
    """Video first (when it fits the bot limit), then the text with the buttons."""
    work = work_dir_for(job_id)
    try:
        if key:
            tg.send_video(materialize(key, work), video_caption)
        tg.send_message(text, buttons=buttons)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _need_telegram() -> bool:
    return tg.configured()


# ------------------------------------------------------------------ approval


@handler("autopilot.approval_request")
def approval_request(ctx: JobContext) -> dict:
    clip_id = ctx.payload["clip_id"]
    with session_scope() as db:
        clip = db.get(Clip, clip_id)
        pubs = list(db.scalars(select(Publication).where(Publication.clip_id == clip_id,
                                                         Publication.status == "awaiting_approval")
                               .order_by(Publication.scheduled_for)))
        if clip is None or clip.approval_status != "pending" or not pubs:
            return {"skipped": "nothing waiting"}
        if not _need_telegram():
            return {"skipped": "telegram not configured; approve in the dashboard"}
        title = _clip_title(db, clip)
        lines = [f"🎬 <b>{tg.esc(title)}</b>", f"{clip.end - clip.start:.0f} s", "", "<b>Gepland</b>"]
        lines += [f"• {LABEL[p.platform]}: {local(db, p.scheduled_for)} ({p.mode})" for p in pubs]
        cap = _caption(db, clip_id, pubs[0].platform)
        if cap:
            lines += ["", "<b>Tekst</b>", tg.esc(cap.caption[:700])]
        lines += ["", "Niets gaat online zonder jouw ja.", f"Ref: C-{clip_id}"]
        key = _render_key(db, clip_id)
        web = get_settings().web_base_url
    buttons = [[("✅ Goedkeuren", f"ok:{clip_id}"), ("❌ Afwijzen", f"no:{clip_id}")]]
    if web.startswith("https://"):
        buttons.append([("Bekijk in dashboard", f"{web}/clips/{clip_id}")])
    _send_with_video(ctx.job_id, key, f"🎬 {tg.esc(title)}", "\n".join(lines), buttons)
    with session_scope() as db:
        for p in db.scalars(select(Publication).where(Publication.clip_id == clip_id,
                                                      Publication.status == "awaiting_approval")):
            p.alerts = {**(p.alerts or {}), "approval": core.now_utc().isoformat()}
    return {"sent": True}


# ------------------------------------------------------------------ hand-off (package mode)


@handler("publish.handoff")
def publish_handoff(ctx: JobContext) -> dict:
    """At the planned time: send the video and texts to the user's phone to post it themselves."""
    pid = ctx.payload["publication_id"]
    with session_scope() as db:
        pub = db.get(Publication, pid)
        if pub is None or pub.status in ("cancelled", "published", "package_ready"):
            return {"skipped": pub.status if pub else "missing"}
        clip = db.get(Clip, pub.clip_id)
        if clip.approval_status != "approved":
            pub.status, pub.error = "blocked", "Clip is niet goedgekeurd"
            raise BlockedError("Clip not approved by the user")
        if pub.scheduled_for and (core.aware(pub.scheduled_for) - core.now_utc()).total_seconds() > 60:
            raise RetryLater((core.aware(pub.scheduled_for) - core.now_utc()).total_seconds(), "not yet")
        cap = _caption(db, clip.id, pub.platform)
        title = _clip_title(db, clip)
        lines = [f"📲 <b>Nu posten op {LABEL[pub.platform]}</b>", tg.esc(title), ""]
        if cap and cap.title:
            lines += ["<b>Titel</b>", f"<code>{tg.esc(cap.title)}</code>", ""]
        if cap:
            lines += ["<b>Beschrijving</b>", f"<code>{tg.esc(cap.caption)}</code>", ""]
        lines += ["Zet het label voor betaalde samenwerking aan.",
                  "Gepost? <b>Antwoord op dit bericht met de link</b>, dan start ik de Clip Army-timer.",
                  f"Ref: P-{pid}"]
        key = _render_key(db, clip.id)
        pub.status = "package_ready"
        pub.alerts = {**(pub.alerts or {}), "handoff": core.now_utc().isoformat()}
        audit(db, "publication.handoff", "publication", pid, campaign_id=clip.campaign_id, platform=pub.platform)
        notify(db, "info", f"Nu posten op {LABEL[pub.platform]}", title, campaign_id=clip.campaign_id,
               link="/approvals")
    if _need_telegram():
        _send_with_video(ctx.job_id, key, f"{LABEL[pub.platform]}: {tg.esc(title)}", "\n".join(lines), None)
    return {"handoff": True}


# ------------------------------------------------------------------ alerts


@handler("autopilot.alert")
def alert(ctx: JobContext) -> dict:
    kind, pid = ctx.payload["kind"], ctx.payload["publication_id"]
    with session_scope() as db:
        pub = db.get(Publication, pid)
        if pub is None:
            return {"skipped": "missing"}
        clip = db.get(Clip, pub.clip_id)
        title = tg.esc(_clip_title(db, clip))
        label = LABEL[pub.platform]
        ca = get_settings().cliparmy_url
        buttons = None
        if kind == "live":
            if pub.submitted_at:
                return {"skipped": "already submitted"}
            text = (f"✅ <b>Live op {label}</b>\n{title}\n{tg.esc(pub.url or '')}\n\n"
                    f"Dien de link in bij Clip Army vóór <b>{local(db, pub.submission_deadline)}</b>.\nRef: P-{pid}")
            buttons = [[("Open Clip Army", ca)], [("✅ Ingediend", f"sub:{pid}")]]
            notify(db, "info", f"Live op {label}: indienen bij Clip Army", pub.url or "", campaign_id=clip.campaign_id,
                   link="/approvals")
        elif kind == "submit_reminder":
            if pub.submitted_at:
                return {"skipped": "already submitted"}
            text = (f"⏰ Nog een uur om in te dienen bij Clip Army (tot {local(db, pub.submission_deadline)})\n"
                    f"{label}: {tg.esc(pub.url or '')}\nRef: P-{pid}")
            buttons = [[("Open Clip Army", ca)], [("✅ Ingediend", f"sub:{pid}")]]
        elif kind == "submit_missed":
            if pub.submitted_at:
                return {"skipped": "already submitted"}
            text = (f"⚠️ De indientermijn voor {label} is verlopen ({local(db, pub.submission_deadline)}).\n"
                    f"{tg.esc(pub.url or '')}\nDien hem toch in als Clip Army dat nog toestaat.\nRef: P-{pid}")
            buttons = [[("✅ Toch ingediend", f"sub:{pid}")]]
            notify(db, "warning", "Clip Army-termijn verlopen", pub.url or "", campaign_id=clip.campaign_id)
        elif kind == "draft":
            cap = _caption(db, clip.id, pub.platform)
            text = (f"📥 <b>Concept staat in je TikTok-inbox</b>\n{title}\n\nOpen TikTok, tik op de melding en plaats "
                    "het concept. Plak deze tekst als beschrijving en zet 'Content openbaar maken' aan "
                    "(betaalde samenwerking):\n\n"
                    f"<code>{tg.esc(cap.caption if cap else '')}</code>\n\n"
                    f"Gepost? <b>Antwoord op dit bericht met de link.</b>\nRef: P-{pid}")
            pub.alerts = {**(pub.alerts or {}), "handoff": core.now_utc().isoformat()}
        elif kind == "approval_reminder":
            if pub.status != "awaiting_approval":
                return {"skipped": pub.status}
            text = (f"⏳ {title} staat over een uur gepland op {label} ({local(db, pub.scheduled_for)}) "
                    f"maar is nog niet goedgekeurd.\nRef: C-{clip.id}")
            buttons = [[("✅ Goedkeuren", f"ok:{clip.id}"), ("❌ Afwijzen", f"no:{clip.id}")]]
        elif kind == "link_reminder":
            if pub.status not in ("draft_ready", "package_ready"):
                return {"skipped": pub.status}
            text = (f"🔗 Heb je {title} al op {label} gezet? Antwoord op dit bericht met de link, "
                    f"dan houd ik de Clip Army-termijn bij.\nRef: P-{pid}")
        else:
            raise ValueError(kind)
    if not _need_telegram():
        return {"skipped": "telegram not configured"}
    tg.send_message(text, buttons=buttons)
    return {"sent": kind}


# ------------------------------------------------------------------ periodic


@handler("autopilot.sweep")
def autopilot_sweep(ctx: JobContext) -> dict:
    with session_scope() as db:
        return core.sweep(db)


@handler("autopilot.supply_check")
def supply_check(ctx: JobContext) -> dict:
    """Morning check: warn when fewer clips are planned for the next two days than the schedule asks for."""
    with session_scope() as db:
        s = core.supply(db)
        short = {p: v for p, v in s.items() if v["short"] > 0}
        waiting = db.scalar(select(Clip.id).where(Clip.approval_status == "pending", Clip.status == "ready").limit(1))
        if short:
            parts = ", ".join(f"{LABEL[p]} {v['planned']}/{v['wanted']}" for p, v in short.items())
            notify(db, "warning", "Te weinig clips voor de komende 2 dagen", parts, link="/campaigns")
    if short and _need_telegram():
        msg = (f"📉 Gepland voor de komende 2 dagen: {tg.esc(parts)}.\n"
               + ("Er wachten clips op je goedkeuring. " if waiting else "")
               + "Voeg een nieuwe Clip Army-campagne of bronvideo toe in het dashboard. "
               "Ik plaats nooit opvulclips onder de kwaliteitsgrens.")
        tg.send_message(msg)
    return {"supply": s}
