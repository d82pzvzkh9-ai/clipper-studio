"""Dashboard sign-in, session tokens and the admin-token path."""

import pytest
from fastapi.testclient import TestClient

from app import security
from app.api.routers import auth as auth_router
from app.config import get_settings


@pytest.fixture
def secured(monkeypatch):
    pw_hash = security.hash_password("correct horse battery", iterations=1000)
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", pw_hash)
    monkeypatch.setenv("ADMIN_TOKEN", "machine-token-123")
    get_settings.cache_clear()
    auth_router._failures.clear()
    from app.main import app

    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


def test_hash_and_verify(monkeypatch):
    h = security.hash_password("s3cret-passphrase", iterations=1000)
    assert h.startswith("pbkdf2_sha256$1000$")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", h)
    get_settings.cache_clear()
    try:
        assert security.verify_password("s3cret-passphrase")
        assert not security.verify_password("wrong")
    finally:
        get_settings.cache_clear()


def test_protected_routes_need_auth(secured):
    assert secured.get("/api/health").status_code == 200
    assert secured.get("/api/auth/status").json() == {"auth_enabled": True, "password_login": True}
    assert secured.get("/api/campaigns").status_code == 401
    assert secured.get("/api/campaigns", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert secured.get("/api/campaigns", headers={"Authorization": "Bearer machine-token-123"}).status_code == 200


def test_login_flow(secured):
    assert secured.post("/api/auth/login", json={"password": "nope"}).status_code == 401
    r = secured.post("/api/auth/login", json={"password": "correct horse battery"})
    assert r.status_code == 200
    token = r.json()["token"]
    assert token.startswith("s.")
    assert secured.get("/api/campaigns", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    # media URLs pass the token as a query parameter
    assert secured.get(f"/api/overview?token={token}").status_code == 200


def test_tampered_and_expired_sessions(secured):
    token, _ = security.issue_session()
    prefix, body, sig = token.split(".")
    assert not security.verify_session(f"{prefix}.{body}x.{sig}")
    assert not security.verify_session(f"{prefix}.{body}.{sig[:-2]}AA")
    expired, _ = security.issue_session(hours=-1)
    assert not security.verify_session(expired)
    assert secured.get("/api/campaigns", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_login_throttled(secured):
    for _ in range(auth_router.MAX_FAILURES):
        assert secured.post("/api/auth/login", json={"password": "bad"}).status_code == 401
    r = secured.post("/api/auth/login", json={"password": "correct horse battery"})
    assert r.status_code == 429


def test_dev_mode_open_without_auth():
    get_settings.cache_clear()
    from app.main import app

    with TestClient(app) as c:
        assert c.get("/api/campaigns").status_code == 200
        assert c.post("/api/auth/login", json={"password": "x"}).json()["auth_enabled"] is False
