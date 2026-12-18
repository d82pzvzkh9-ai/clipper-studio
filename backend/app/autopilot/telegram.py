"""Minimal Telegram Bot API client for the autopilot's phone alerts.

Only the chat in TELEGRAM_CHAT_ID can act on buttons or send links; everything else is ignored.
No secrets are ever sent through the bot.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import httpx

from app.config import get_settings

API = "https://api.telegram.org"
MAX_VIDEO_BYTES = 50 * 1024 * 1024  # Bot API upload limit


class TelegramError(RuntimeError):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.telegram_bot_token and s.telegram_chat_id)


def esc(text: str | None) -> str:
    return html.escape(text or "", quote=False)


def keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    """[[(label, callback_data or https url)]] -> inline keyboard markup."""
    return {"inline_keyboard": [[{"text": label, "url": v} if v.startswith("https://") else {"text": label, "callback_data": v}
                                 for label, v in row] for row in rows]}


def _call(method: str, *, data: dict | None = None, files: dict | None = None, timeout: float = 30) -> dict:
    token = get_settings().telegram_bot_token
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN is not set")
    try:
        r = httpx.post(f"{API}/bot{token}/{method}", data=data, files=files, timeout=timeout)
    except httpx.HTTPError as e:
        raise TelegramError(f"Telegram {method} failed: {e.__class__.__name__}") from e
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or not body.get("ok"):
        raise TelegramError(f"Telegram {method}: HTTP {r.status_code} {body.get('description', '')}"[:300])
    return body["result"]


def send_message(text: str, *, buttons: list[list[tuple[str, str]]] | None = None, chat_id: str | None = None) -> dict:
    data = {"chat_id": chat_id or get_settings().telegram_chat_id, "text": text[:4096], "parse_mode": "HTML",
            "disable_web_page_preview": "true"}
    if buttons:
        data["reply_markup"] = json.dumps(keyboard(buttons))
    return _call("sendMessage", data=data)


def send_video(path: Path, caption: str = "", *, buttons: list[list[tuple[str, str]]] | None = None) -> dict | None:
    """Send the clip itself; returns None (and the caller sends text only) when it is over the bot limit."""
    if path.stat().st_size > MAX_VIDEO_BYTES:
        return None
    data = {"chat_id": get_settings().telegram_chat_id, "caption": caption[:1024], "parse_mode": "HTML",
            "supports_streaming": "true"}
    if buttons:
        data["reply_markup"] = json.dumps(keyboard(buttons))
    with path.open("rb") as f:
        return _call("sendVideo", data=data, files={"video": (path.name, f, "video/mp4")}, timeout=300)


def answer_callback(callback_id: str, text: str) -> None:
    try:
        _call("answerCallbackQuery", data={"callback_query_id": callback_id, "text": text[:200]})
    except TelegramError:
        pass  # the button spinner just times out


def clear_buttons(chat_id: str | int, message_id: int) -> None:
    try:
        _call("editMessageReplyMarkup", data={"chat_id": chat_id, "message_id": message_id,
                                              "reply_markup": json.dumps({"inline_keyboard": []})})
    except TelegramError:
        pass


def get_updates(offset: int | None, timeout: int = 50) -> list[dict]:
    data = {"timeout": timeout, "allowed_updates": json.dumps(["message", "callback_query"])}
    if offset is not None:
        data["offset"] = offset
    return _call("getUpdates", data=data, timeout=timeout + 15)
