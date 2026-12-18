"""Telegram bot loop: the user's approvals, Clip Army confirmations and post links from their phone.

Run with `python -m app.autopilot.bot` (a separate service in docker-compose). Long-polls Telegram,
so no public webhook URL is needed. Only messages from TELEGRAM_CHAT_ID are acted on.
"""

from __future__ import annotations

import logging
import re
import signal
import threading

from app.autopilot import core
from app.autopilot import telegram as tg
from app.config import get_settings
from app.db import session_scope
from app.models import Publication, Setting

log = logging.getLogger("clipper.bot")
OFFSET_KEY = "telegram:offset"
URL_RE = re.compile(r"https://[^\s<>\"]+")
REF_RE = re.compile(r"Ref: ([CP])-([0-9a-f]{8,32})")
_stop = threading.Event()


def _authorised(chat_id) -> bool:
    return str(chat_id) == str(get_settings().telegram_chat_id or "")


def handle_update(u: dict) -> str | None:
    """Process one Telegram update. Returns a short description (for logs/tests)."""
    if cq := u.get("callback_query"):
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        if not _authorised(chat_id):
            tg.answer_callback(cq["id"], "Niet toegestaan.")
            return "unauthorised callback"
        action, _, ref = (cq.get("data") or "").partition(":")
        try:
            with session_scope() as db:
                if action == "ok":
                    pubs = core.approve(db, ref, actor="telegram")
                    from app.autopilot.jobs import LABEL, local
                    reply = "✅ Goedgekeurd. " + ("; ".join(f"{LABEL[p.platform]} {local(db, p.scheduled_for)}"
                                                           for p in pubs) or "Geen open tijdstippen.")
                elif action == "no":
                    core.reject(db, ref, actor="telegram")
                    reply = "❌ Afgewezen. Deze clip wordt niet geplaatst."
                elif action == "sub":
                    core.mark_submitted(db, ref, actor="telegram")
                    reply = "👍 Genoteerd als ingediend bij Clip Army."
                else:
                    reply = "Onbekende actie."
        except (LookupError, ValueError) as e:
            reply = f"Kon dat niet doen: {e}"
        tg.answer_callback(cq["id"], reply)
        if msg.get("message_id"):
            tg.clear_buttons(chat_id, msg["message_id"])
        tg.send_message(tg.esc(reply), chat_id=str(chat_id))
        return f"{action}:{ref}"

    msg = u.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    text = (msg.get("text") or "").strip()
    if not chat_id:
        return None
    if not _authorised(chat_id):
        if text.startswith("/start"):
            # Only tells the sender their own chat id, needed once for TELEGRAM_CHAT_ID.
            tg.send_message(f"Je chat-id is <code>{chat_id}</code>. Zet dit als TELEGRAM_CHAT_ID op de server.",
                            chat_id=str(chat_id))
            return "chat id sent"
        return "ignored"
    if text.startswith("/start"):
        tg.send_message("Gekoppeld. Hier krijg je clips om goed te keuren en Clip Army-herinneringen.",
                        chat_id=str(chat_id))
        return "start"
    if text.startswith("/plan"):
        return _send_plan(chat_id)
    replied = (msg.get("reply_to_message") or {})
    ref = REF_RE.search((replied.get("text") or "") + "\n" + (replied.get("caption") or ""))
    url = URL_RE.search(text)
    if ref and ref.group(1) == "P" and url:
        try:
            with session_scope() as db:
                pub = db.get(Publication, ref.group(2))
                if pub is None:
                    raise LookupError("onbekende post")
                core.register_manual_post(db, pub, url.group(0), actor="telegram")
            return f"link:{ref.group(2)}"
        except (LookupError, ValueError) as e:
            tg.send_message(f"Kon de link niet opslaan: {tg.esc(str(e))}", chat_id=str(chat_id))
            return "link failed"
    if url:
        tg.send_message("Antwoord met de link óp het bericht van de clip (vasthouden → Beantwoorden), "
                        "dan weet ik bij welke post hij hoort.", chat_id=str(chat_id))
        return "url without ref"
    return None


def _send_plan(chat_id) -> str:
    from sqlalchemy import select

    from app.autopilot.jobs import LABEL, local

    with session_scope() as db:
        rows = list(db.scalars(select(Publication).where(Publication.status.in_(("awaiting_approval", "scheduled")),
                                                         Publication.scheduled_for >= core.now_utc())
                               .order_by(Publication.scheduled_for).limit(15)))
        lines = [f"{local(db, p.scheduled_for)} {LABEL[p.platform]}"
                 + (" (wacht op goedkeuring)" if p.status == "awaiting_approval" else "") for p in rows]
    tg.send_message("<b>Planning</b>\n" + ("\n".join(lines) or "Niets gepland."), chat_id=str(chat_id))
    return "plan"


def _offset(new: int | None = None) -> int | None:
    with session_scope() as db:
        s = db.get(Setting, OFFSET_KEY)
        if new is None:
            return (s.value or {}).get("offset") if s else None
        if s is None:
            db.add(Setting(key=OFFSET_KEY, value={"offset": new}))
        else:
            s.value = {"offset": new}
        return new


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if not get_settings().telegram_bot_token:
        log.warning("TELEGRAM_BOT_TOKEN not set; bot idle")
        signal.signal(signal.SIGTERM, lambda *_: _stop.set())
        _stop.wait()
        return
    signal.signal(signal.SIGTERM, lambda *_: _stop.set())
    signal.signal(signal.SIGINT, lambda *_: _stop.set())
    offset = _offset()
    log.info("telegram bot started")
    while not _stop.is_set():
        try:
            updates = tg.get_updates(offset)
        except tg.TelegramError as e:
            log.warning("%s", e)
            _stop.wait(10)
            continue
        for u in updates:
            try:
                log.info("update %s -> %s", u.get("update_id"), handle_update(u))
            except Exception:
                log.exception("update %s failed", u.get("update_id"))
            offset = _offset(int(u["update_id"]) + 1)


if __name__ == "__main__":
    main()
