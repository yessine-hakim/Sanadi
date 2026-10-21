"""POST /agent/compose: stateless wording endpoint that goes through the AI gateway (core.llm)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from core import llm
from core.config import settings
from main import app

H = {"X-Internal-Key": "k"}


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(settings, "internal_api_key", "k")


def _fake(monkeypatch, payload):
    calls = []

    async def achat(tier, messages, **kwargs):
        calls.append((tier, messages, kwargs))
        text = payload if isinstance(payload, str) else json.dumps(payload)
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


def test_urgent_skips_daily_cap(monkeypatch):
    calls = _fake(monkeypatch, {"patient": "Hi."})
    _post(_body("urgent", patient=_SIG))
    _post(_body("digest", patient=_SIG))
    assert calls[0][2]["user_id"] is None
    assert calls[1][2]["user_id"] == 5
    kw = calls[1][2]
    assert calls[1][0] == "large" and kw["feature"] == "care_compose"
    assert kw["temperature"] == 0.3 and kw["max_tokens"] == 1024
    assert kw["response_format"] == {"type": "json_object"}


def test_missing_role_is_502(monkeypatch):
    _fake(monkeypatch, {"patient": "Hi."})
    assert _post(_body(patient=_SIG, doctor=_SIG)).status_code == 502


def test_extra_role_is_502(monkeypatch):
    _fake(monkeypatch, {"patient": "Hi.", "caregiver": "Leak."})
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
    user = calls[0][1][1]["content"]
    caregiver_block = user.split("ROLE: caregiver")[1].split("ROLE: doctor")[0]
    assert "sleep" in caregiver_block and "0.91" not in caregiver_block
    assert "0.91" in user.split("ROLE: doctor")[1]
