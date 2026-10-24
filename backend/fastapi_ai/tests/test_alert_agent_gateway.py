"""Alert wording goes through the AI gateway (core.llm)."""

from __future__ import annotations

import json

import pytest

from core import llm
from monitoring.services.alert_generator import generate_alert_with_llm

_FUSION = {"category": "diabetes_confirmed", "evidence": {}, "features": {}, "dr_grade": 0}
_ALERT = {"title": "Risk is HIGH", "explanation": "Because.", "next_steps": ["See a doctor", "Log glucose"]}


def _result(text):
    return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: True)


def test_alert_returns_title_and_message_from_json(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result(json.dumps(_ALERT)))

    title, message = generate_alert_with_llm("HIGH", None, _FUSION)

    assert title == "Risk is HIGH"
    assert message == "Because.\n\nNext steps:\n1. See a doctor\n2. Log glucose"
    args, kwargs = calls[0]
    assert args[0] == "small" and args[1][0]["role"] == "user"
    assert kwargs["feature"] == "alert"
    assert kwargs["temperature"] == 0.3 and kwargs["max_tokens"] == 600
    assert kwargs["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize("exc", [llm.AIUnavailable("down"), llm.AIQuotaExceeded("cap")])
def test_alert_returns_none_on_ai_unavailable_unconfigured_or_quota(monkeypatch, exc):
    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(llm, "chat", boom)
    assert generate_alert_with_llm("HIGH", None, _FUSION) is None

    monkeypatch.setattr(llm, "is_configured", lambda: False)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("chat must not be called"))
    assert generate_alert_with_llm("HIGH", None, _FUSION) is None


@pytest.mark.parametrize("text", ["", "not json", json.dumps({"title": "x"})])
def test_alert_returns_none_on_empty_bad_or_incomplete(monkeypatch, text):
    monkeypatch.setattr(llm, "chat", lambda *a, **k: _result(text))
    assert generate_alert_with_llm("HIGH", None, _FUSION) is None


def test_alert_forwards_user_id(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(k) or _result(json.dumps(_ALERT)))

    generate_alert_with_llm("HIGH", None, _FUSION, user_id=42)

    assert calls[0]["user_id"] == 42


def test_alert_prompt_describes_category_not_probability(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(a) or _result(json.dumps(_ALERT)))

    generate_alert_with_llm("HIGH", "LOW", _FUSION)

    prompt = calls[0][1][0]["content"]
    assert "diabetes confirmed" in prompt and "Tier just changed from LOW to HIGH" in prompt
    assert "P(diabetes)" not in prompt and "%" not in prompt
