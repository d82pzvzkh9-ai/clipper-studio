"""Common publisher interface, OAuth helpers and errors."""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app.config import get_settings


class PublishError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False, response: dict | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.response = response or {}


class NotConfigured(PublishError):
    pass


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: datetime | None
    scopes: list[str]
    external_id: str
    display_name: str
    meta: dict = field(default_factory=dict)


@dataclass
class UploadResult:
    """`status`: processing | published | failed. Only `published` after platform confirmation."""

    status: str
    external_id: str | None = None
    url: str | None = None
    response: dict = field(default_factory=dict)
    poll_after: float = 20


@dataclass
class Metrics:
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    avg_watch_seconds: float | None = None
    completion_rate: float | None = None
    extra: dict = field(default_factory=dict)


def expires_in(seconds: int | None) -> datetime | None:
    return datetime.now(timezone.utc) + timedelta(seconds=int(seconds)) if seconds else None


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def redirect_uri(platform: str) -> str:
    return f"{get_settings().api_base_url}/api/oauth/{platform}/callback"


def check(r: httpx.Response, what: str) -> dict:
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text[:500]}
    if r.status_code >= 400:
        retry = r.status_code in (429, 500, 502, 503, 504)
        raise PublishError(f"{what} failed: HTTP {r.status_code} {str(data)[:400]}", retryable=retry, response=data)
    return data


class Publisher:
    platform: str = ""
    scopes: list[str] = []

    def configured(self) -> bool:
        raise NotImplementedError

    def setup_help(self) -> str:
        raise NotImplementedError

    def authorize_url(self, state: str, code_challenge: str | None) -> str:
        raise NotImplementedError

    def exchange_code(self, code: str, code_verifier: str | None) -> TokenSet:
        raise NotImplementedError

    def refresh(self, refresh_token: str) -> TokenSet | None:
        raise NotImplementedError

    def account_info(self, access_token: str, meta: dict) -> dict:
        """Live info needed before posting (e.g. TikTok creator_info)."""
        return {}

    def upload(self, *, access_token: str, meta: dict, video: Path, caption: dict, mode: str,
               options: dict) -> UploadResult:
        raise NotImplementedError

    def status(self, *, access_token: str, meta: dict, external_id: str, response: dict) -> UploadResult:
        raise NotImplementedError

    def metrics(self, *, access_token: str, meta: dict, external_id: str) -> Metrics:
        raise NotImplementedError
