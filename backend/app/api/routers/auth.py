"""Dashboard sign-in. A single operator account; the password comes from the environment."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.events import audit
from app.security import issue_session, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

WINDOW_S = 900
MAX_FAILURES = 8
_failures: dict[str, deque[float]] = defaultdict(deque)


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _recent(ip: str) -> deque[float]:
    q = _failures[ip]
    while q and q[0] < time.time() - WINDOW_S:
        q.popleft()
    return q


class LoginIn(BaseModel):
    password: str


@router.get("/status")
def status():
    s = get_settings()
    return {"auth_enabled": s.auth_enabled, "password_login": bool(s.admin_password_hash or s.admin_password)}


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    ip = _client(request)
    if not s.auth_enabled:
        return {"token": None, "expires_at": None, "auth_enabled": False}
    if not (s.admin_password_hash or s.admin_password):
        raise HTTPException(400, "Password sign-in is not configured. Set ADMIN_PASSWORD_HASH.")
    fails = _recent(ip)
    if len(fails) >= MAX_FAILURES:
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
    if not verify_password(body.password):
        fails.append(time.time())
        audit(db, "auth.failed", "auth", ip, actor="anonymous")
        db.commit()
        raise HTTPException(401, "Wrong password")
    fails.clear()
    token, exp = issue_session()
    audit(db, "auth.login", "auth", ip, actor="user")
    db.commit()
    return {"token": token, "expires_at": exp, "auth_enabled": True}
