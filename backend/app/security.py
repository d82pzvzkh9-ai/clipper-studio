"""Encryption of secrets at rest (OAuth tokens) and API auth."""

import base64
import hashlib
import hmac
import json
import os
import time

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


# ------------------------------------------------------------------ passwords and sessions

PBKDF2_ITERATIONS = 600_000


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str) -> bool:
    s = get_settings()
    if s.admin_password_hash:
        try:
            algo, iters, salt, digest = s.admin_password_hash.split("$")
            if algo != "pbkdf2_sha256":
                return False
            dk = hashlib.pbkdf2_hmac("sha256", password.encode(), _unb64(salt), int(iters))
            return hmac.compare_digest(dk, _unb64(digest))
        except ValueError:
            return False
    if s.admin_password:
        return hmac.compare_digest(password.encode(), s.admin_password.encode())
    return False


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _session_key() -> bytes:
    s = get_settings()
    secret = s.session_secret or s.admin_token or s.admin_password_hash or s.admin_password
    if not secret:
        raise RuntimeError("No secret available to sign sessions")
    return hashlib.sha256(b"clipper-session:" + secret.encode()).digest()


def issue_session(hours: int | None = None) -> tuple[str, int]:
    exp = int(time.time()) + 3600 * (hours or get_settings().session_hours)
    body = _b64(json.dumps({"sub": "admin", "exp": exp}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_session_key(), body.encode(), hashlib.sha256).digest())
    return f"s.{body}.{sig}", exp


def verify_session(token: str) -> bool:
    try:
        prefix, body, sig = token.split(".")
    except ValueError:
        return False
    if prefix != "s":
        return False
    good = _b64(hmac.new(_session_key(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, good):
        return False
    try:
        data = json.loads(_unb64(body))
    except ValueError:
        return False
    return data.get("sub") == "admin" and int(data.get("exp", 0)) > time.time()


def token_valid(supplied: str | None) -> bool:
    s = get_settings()
    if not supplied:
        return False
    if s.admin_token and hmac.compare_digest(supplied, s.admin_token):
        return True
    return verify_session(supplied)


def require_admin(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None, include_in_schema=False),
) -> None:
    """Accepts the ADMIN_TOKEN (automation) or a signed dashboard session. Open only in dev with no auth configured."""
    s = get_settings()
    if not s.auth_enabled:
        if s.is_production:
            raise HTTPException(500, "Authentication is not configured")
        return
    supplied = None
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:]
    elif token:  # media URLs in <video> tags cannot send headers
        supplied = token
    if not token_valid(supplied):
        raise HTTPException(401, "Unauthorized")


if __name__ == "__main__":  # python -m app.security hash-password
    import getpass
    import sys

    if sys.argv[1:] != ["hash-password"]:
        sys.exit("usage: python -m app.security hash-password")
    pw = getpass.getpass("Password: ")
    if len(pw) < 10 or pw != getpass.getpass("Repeat: "):
        sys.exit("Passwords must match and be at least 10 characters.")
    print(hash_password(pw))
