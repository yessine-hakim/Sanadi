"""Alert wording and the risk reasoner agent go through the AI gateway (core.llm)."""

from __future__ import annotations

import asyncio
import json

import pytest

from agent.agents import risk_reasoner_agent
from agent.schemas import PatientContext
from core import llm
from monitoring.services.alert_generator import generate_alert_with_llm

_FUSION = {"p_finale": 0.8, "confidence_factor": 0.9, "n_models_used": 2, "features": {}, "dr_grade": 0}
_ALERT = {"title": "Risk is HIGH", "explanation": "Because.", "next_steps": ["See a doctor", "Log glucose"]}


def _result(text):
    return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: True)


def _ctx(patient_id=5):
    return PatientContext(patient_id=patient_id, nutrition={}, psychology={}, care_team={})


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


def test_reasoner_uses_large_tier_and_patient_id(monkeypatch):
    calls = []

    async def fake(*a, **k):
        calls.append((a, k))
        return _result(json.dumps({"risk_tier": "HIGH", "priority_level": "high", "key_signals": ["x"]}))

    monkeypatch.setattr(llm, "achat", fake)

    out = asyncio.run(risk_reasoner_agent.run(_ctx(5), "cron"))

    assert out.risk_tier == "HIGH" and out.should_dispatch is True
    args, kwargs = calls[0]
    assert args[0] == "large"
    assert [m["role"] for m in args[1]] == ["system", "user"]
    assert kwargs["user_id"] == 5 and kwargs["feature"] == "risk_reasoner"
    assert kwargs["temperature"] == 0.3 and kwargs["max_tokens"] == 1024
    assert kwargs["response_format"] == {"type": "json_object"}


def test_reasoner_falls_back_to_defaults_on_bad_json(monkeypatch):
    async def fake(*a, **k):
        return _result("not json")

    monkeypatch.setattr(llm, "achat", fake)

    out = asyncio.run(risk_reasoner_agent.run(_ctx(), "cron"))

    assert out.risk_tier == "LOW" and out.should_dispatch is False
