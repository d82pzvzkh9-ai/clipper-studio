from pathlib import Path

import pytest

from app.jobs.queue import BlockedError
from app.services import transcribe as t


class QuotaError(Exception):
    code = "insufficient_quota"


def _no_credit(*a, **k):
    raise QuotaError("Error code: 429 - You have no credits remaining.")


def test_openai_without_credit_falls_back_to_local(monkeypatch):
    monkeypatch.setattr(t, "_openai", _no_credit)
    monkeypatch.setattr(t, "_local", lambda *a, **k: {"provider": "local:test", "words": []})
    monkeypatch.setattr(t.get_settings(), "openai_api_key", "sk-test")
    res, cost = t.transcribe(Path("x.mp4"), Path("."), provider="openai")
    assert res["provider"] == "local:test" and cost == 0.0


def test_openai_without_credit_and_no_local_blocks(monkeypatch):
    def broken_local(*a, **k):
        raise RuntimeError("model download failed")

    monkeypatch.setattr(t, "_openai", _no_credit)
    monkeypatch.setattr(t, "_local", broken_local)
    monkeypatch.setattr(t.get_settings(), "openai_api_key", "sk-test")
    with pytest.raises(BlockedError):
        t.transcribe(Path("x.mp4"), Path("."), provider="openai")


def test_other_openai_errors_are_not_swallowed(monkeypatch):
    def boom(*a, **k):
        raise ValueError("network down")

    monkeypatch.setattr(t, "_openai", boom)
    monkeypatch.setattr(t.get_settings(), "openai_api_key", "sk-test")
    with pytest.raises(ValueError):
        t.transcribe(Path("x.mp4"), Path("."), provider="openai")
