"""POST /agent/compose: stateless wording endpoint that goes through the AI gateway (core.llm)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from core import llm
from core.config import settings
from main import app

H = {"X-Internal-Key": "k"}
ROLES = ("patient", "caregiver", "doctor")


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(settings, "internal_api_key", "k")


def _asked(messages):
    return [r for r in ROLES if f"ROLE: {r}" in messages[1]["content"]]


def _fake(monkeypatch, payload):
    """payload: dict role -> text; each call replies with only the role it was asked about (omitted if absent).
    A str payload is returned verbatim; a callable gets (asked_role) and returns the raw reply text."""
    calls = []

    async def achat(tier, messages, **kwargs):
        calls.append((tier, messages, kwargs))
        asked = _asked(messages)[0]
        if isinstance(payload, str):
            text = payload
        elif callable(payload):
            text = payload(asked)
        else:
            text = json.dumps({asked: payload[asked]} if asked in payload else {})
        return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")

    monkeypatch.setattr(llm, "achat", achat)
    return calls


def _body(urgency="digest", **roles):
    base = {"patient": None, "caregiver": None, "doctor": None}
    base.update(roles)
    return {"patient_id": 5, "urgency": urgency, "roles": base}


def _post(body):
    return TestClient(app, raise_server_exceptions=False).post("/agent/compose", json=body, headers=H)


_SIG = [{"kind": "k", "facts": {"a": 1}}]


def test_returns_only_requested_roles(monkeypatch):
    _fake(monkeypatch, {"patient": "Hi.", "doctor": "Review."})
    r = _post(_body(patient=_SIG, doctor=_SIG))
    assert r.status_code == 200
    assert r.json() == {"patient": "Hi.", "caregiver": None, "doctor": "Review."}


def test_one_call_per_requested_role(monkeypatch):
    calls = _fake(monkeypatch, {"patient": "Hi.", "doctor": "Review."})
    _post(_body(patient=_SIG, doctor=_SIG))
    assert len(calls) == 2
    assert sorted(_asked(c[1])[0] for c in calls) == ["doctor", "patient"]
    assert all(len(_asked(c[1])) == 1 for c in calls)


def test_urgent_skips_daily_cap(monkeypatch):
    calls = _fake(monkeypatch, {"patient": "Hi.", "doctor": "Review."})
    _post(_body("urgent", patient=_SIG, doctor=_SIG))
    urgent = list(calls)
    calls.clear()
    _post(_body("digest", patient=_SIG, doctor=_SIG))
    assert len(urgent) == 2 and all(c[2]["user_id"] is None for c in urgent)
    assert len(calls) == 2 and all(c[2]["user_id"] == 5 for c in calls)
    for tier, _, kw in urgent + calls:
        assert tier == "large" and kw["feature"] == "care_compose"
        assert kw["temperature"] == 0.3 and kw["max_tokens"] == 1024
        assert kw["response_format"] == {"type": "json_object"}


def test_missing_role_is_502(monkeypatch):
    _fake(monkeypatch, {"patient": "Hi."})
    assert _post(_body(patient=_SIG, doctor=_SIG)).status_code == 502


def test_extra_role_is_502(monkeypatch):
    _fake(monkeypatch, lambda asked: json.dumps({asked: "Hi.", "caregiver": "Leak."}) if asked == "patient" else "{}")
    assert _post(_body(patient=_SIG)).status_code == 502


def test_over_long_text_is_502(monkeypatch):
    _fake(monkeypatch, {"patient": "x" * 1201})
    assert _post(_body(patient=_SIG)).status_code == 502


@pytest.mark.parametrize("text", ["not json", "[]", json.dumps({"patient": ""})])
def test_invalid_json_or_empty_is_502(monkeypatch, text):
    _fake(monkeypatch, text)
    assert _post(_body(patient=_SIG)).status_code == 502


def test_gateway_down_is_503(monkeypatch):
    async def boom(*a, **k):
        raise llm.AIUnavailable("down")

    monkeypatch.setattr(llm, "achat", boom)
    assert _post(_body(patient=_SIG)).status_code == 503


def test_requires_internal_key(monkeypatch):
    _fake(monkeypatch, {"patient": "Hi."})
    r = TestClient(app).post("/agent/compose", json=_body(patient=_SIG))
    assert r.status_code == 401


def test_prompt_carries_only_role_facts(monkeypatch):
    calls = _fake(monkeypatch, {"caregiver": "Sleep.", "doctor": "Score."})
    _post(_body(caregiver=[{"kind": "t", "facts": {"themes": ["sleep"]}}], doctor=[{"kind": "s", "facts": {"score": 0.91}}]))
    by_role = {_asked(c[1])[0]: c[1] for c in calls}
    caregiver_text = " ".join(m["content"] for m in by_role["caregiver"])
    doctor_text = " ".join(m["content"] for m in by_role["doctor"])
    assert "sleep" in caregiver_text and "0.91" not in caregiver_text and "ROLE: doctor" not in caregiver_text
    assert "0.91" in doctor_text and "sleep" not in doctor_text
