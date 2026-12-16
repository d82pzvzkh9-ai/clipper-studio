"""Encryption of secrets at rest (OAuth tokens) and API auth."""

import hmac

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, Query

from app.config import get_settings

_DEV_KEY_NOTICE = "Set ENCRYPTION_KEY (Fernet key) to store OAuth tokens."


def _fernet() -> Fernet:
    key = get_settings().encryption_key
    if not key:
        raise RuntimeError(_DEV_KEY_NOTICE)
    return Fernet(key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:  # pragma: no cover - key rotation issue
        raise RuntimeError("Could not decrypt stored credential; was ENCRYPTION_KEY changed?") from e


def require_admin(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None, include_in_schema=False),
) -> None:
    """Single-operator bearer-token auth. Disabled only when no token is configured in dev."""
    s = get_settings()
    if not s.admin_token:
        if s.is_production:
            raise HTTPException(500, "ADMIN_TOKEN not configured")
        return
    supplied = None
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:]
    elif token:  # media URLs in <video> tags cannot send headers
        supplied = token
    if not supplied or not hmac.compare_digest(supplied, s.admin_token):
        raise HTTPException(401, "Unauthorized")
