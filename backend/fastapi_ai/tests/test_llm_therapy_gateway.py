"""Companion replies go through the AI gateway (core.llm)."""

from __future__ import annotations

import json

import pytest

from core import llm
from psychology.llm_therapy import run_therapy_llm

_PAYLOAD = {"reply": "I hear you.", "technique": "grounding", "recommendation": None, "citations": [], "safety_mode": "normal"}


def _result(payload=_PAYLOAD):
    return llm.ChatResult(text=json.dumps(payload), prompt_tokens=1, completion_tokens=1, deployment="d")


def _run(user_text="hello", **kw):
    return run_therapy_llm(
        user_text=user_text,
        mental_state="anxious",
        detected_language="en",
        kb_snippets=[],
        memory_items=[],
        health_context={},
        fusion_summary="x",
        **kw,
    )


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: True)


def test_uses_large_tier_and_forwards_user_id(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result())

    out = _run(user_id=11)

    assert out["reply"] == "I hear you." and out["technique"] == "grounding"
    args, kwargs = calls[0]
    assert args[0] == "large"
    assert [m["role"] for m in args[1]] == ["system", "user"]
    assert kwargs["feature"] == "companion"
    assert kwargs["user_id"] == 11
    assert kwargs["temperature"] == 0.2
    assert kwargs["response_format"] == {"type": "json_object"}


def test_returns_none_when_unconfigured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("chat must not be called"))

    assert _run() is None


def test_returns_none_on_ai_unavailable(monkeypatch):
    def boom(*a, **k):
        raise llm.AIUnavailable("down")

    monkeypatch.setattr(llm, "chat", boom)

    assert _run() is None


def test_quota_exceeded_propagates(monkeypatch):
    def over(*a, **k):
        raise llm.AIQuotaExceeded("cap")

    monkeypatch.setattr(llm, "chat", over)

    with pytest.raises(llm.AIQuotaExceeded):
        _run(user_id=1)


def test_arabic_user_text_reaches_prompt_unescaped(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(a) or _result())

    _run(user_text="أنا قلقان على السكر")

    assert "أنا قلقان على السكر" in calls[0][1][-1]["content"]
