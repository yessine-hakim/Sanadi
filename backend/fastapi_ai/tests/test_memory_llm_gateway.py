"""Memory consolidation and translation go through the AI gateway (core.llm)."""

from __future__ import annotations

import json

import pytest

from core import llm
from core.config import settings
from psychology.memory_consolidation import run_session_consolidation
from psychology.memory_translate import (
    groq_translate_patient_text_to_english,
    translate_summary_strings_for_embedding,
)

_EMPTY = ([], None, False, None)
_PAYLOAD = {"episodic_chunks": [{"text": "fact", "memory_type": "other"}], "semantic_patch": {}}


def _result(text):
    return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")


def _consolidate(**kw):
    return run_session_consolidation(
        summary_dict={"a": 1},
        session_id="s1",
        patient_id=7,
        preferred_language="en",
        avg_distress=None,
        existing_semantic=None,
        **kw,
    )


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(settings, "psychology_consolidation_enabled", True)


def test_consolidation_uses_small_tier_and_patient_id(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result(json.dumps(_PAYLOAD)))

    episodic, merged, _, _ = _consolidate()

    assert episodic[0]["text"] == "fact" and merged is not None
    args, kwargs = calls[0]
    assert args[0] == "small"
    assert [m["role"] for m in args[1]] == ["system", "user"]
    assert kwargs["user_id"] == 7
    assert kwargs["feature"] == "memory_consolidation"
    assert kwargs["temperature"] == 0.15
    assert 512 <= kwargs["max_tokens"] <= 8192
    assert kwargs["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize("exc", [llm.AIUnavailable("down"), llm.AIQuotaExceeded("cap")])
def test_consolidation_returns_empty_on_ai_unavailable(monkeypatch, exc):
    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(llm, "chat", boom)

    assert _consolidate() == _EMPTY


def test_consolidation_returns_empty_when_unconfigured_or_disabled(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("chat must not be called"))
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    assert _consolidate() == _EMPTY

    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(settings, "psychology_consolidation_enabled", False)
    assert _consolidate() == _EMPTY


@pytest.mark.parametrize("exc", [llm.AIUnavailable("down"), llm.AIQuotaExceeded("cap")])
def test_translate_returns_none_on_ai_unavailable(monkeypatch, exc):
    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(llm, "chat", boom)

    assert groq_translate_patient_text_to_english("bonjour", "fr") is None


def test_translate_returns_none_when_unconfigured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("chat must not be called"))

    assert groq_translate_patient_text_to_english("bonjour", "fr") is None


def test_translate_forwards_user_id(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result('"hello"'))

    assert groq_translate_patient_text_to_english("bonjour", "fr", user_id=9) == "hello"
    args, kwargs = calls[0]
    assert args[0] == "small"
    assert kwargs["user_id"] == 9 and kwargs["feature"] == "memory_translate"
    assert kwargs["temperature"] == 0.15 and kwargs["max_tokens"] == 384
    assert "response_format" not in kwargs or kwargs["response_format"] is None

    calls.clear()
    out = translate_summary_strings_for_embedding(
        {"last_patient_message_excerpt": "bonjour", "breakthroughs": ["merci"], "triggers": ["peur"]},
        hint="fr",
        user_id=9,
    )
    assert len(calls) == 3 and all(k["user_id"] == 9 for _, k in calls)
    assert out["breakthroughs"] == ["hello"]
