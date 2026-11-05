"""The message path scores crisis with psychology.crisis and replies in the patient's language."""

from __future__ import annotations

from datetime import datetime

import pytest

import psychology.repositories as repositories
import psychology.service as service_mod
from core import llm
from psychology import crisis
from psychology.schemas import EmotionLabel, FusionOutput, MessageRequest, Modality
from psychology.storage import InMemoryCrisisStore, InMemoryMemoryStore, SessionRecord


class _EmptyKB:
    def search(self, *a, **k):
        return []


@pytest.fixture
def gate(monkeypatch):
    calls = []
    monkeypatch.setattr(repositories, "set_physician_review_required", lambda pool, pid, v: calls.append((pid, v)))
    monkeypatch.setattr(repositories, "get_physician_review_required", lambda pool, pid: bool(calls))
    monkeypatch.setattr(repositories, "get_patient_health_context", lambda pool, pid: {})
    return calls


def _service(monkeypatch, preferred="en"):
    monkeypatch.setattr(service_mod, "get_knowledge_base", lambda: _EmptyKB())
    store = InMemoryCrisisStore()
    svc = service_mod.PsychologyService(pool=object(), crisis_events=store, memories=InMemoryMemoryStore())
    fusion = FusionOutput(label=EmotionLabel.distressed, distress_score=0.7, confidence=0.8,
                          stress_level=7, sentiment_score=-0.6, modalities_used=[Modality.text])
    monkeypatch.setattr(svc, "_fusion", lambda payload: fusion)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: llm.ChatResult(text="A plain reply.", prompt_tokens=1, completion_tokens=1, deployment="d"))
    svc._sessions.create_session(
        SessionRecord(session_id="s1", patient_id=7, preferred_language=preferred, started_at=datetime(2026, 1, 1))
    )
    return svc, store


def _send(svc, text):
    return svc.handle_message(MessageRequest(session_id="s1", patient_id=7, text=text))


def test_derja_arabic_crisis_locks_with_llm_down(monkeypatch, gate):
    svc, store = _service(monkeypatch)
    out = _send(svc, "باش نقتل روحي الليلة")
    assert out.crisis_detected is True
    assert out.reply == crisis.SAFE_CRISIS_REPLIES["darija"]
    assert out.physician_review_required is True
    assert [e.patient_id for e in store.list()] == [7]


def test_indirect_message_locks_when_llm_says_high(monkeypatch, gate):
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: "high")
    svc, _ = _service(monkeypatch)
    assert _send(svc, "I gave away my things today").crisis_detected is True


@pytest.mark.parametrize("text, key", [("Je veux mourir", "fr"), ("أريد أن أموت", "ar"), ("I want to die", "en")])
def test_safe_reply_in_message_language(monkeypatch, gate, text, key):
    svc, _ = _service(monkeypatch)
    out = _send(svc, text)
    assert out.crisis_detected is True
    assert out.reply == crisis.SAFE_CRISIS_REPLIES[key]


def test_mixed_language_falls_back_to_session_language(monkeypatch, gate):
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: "high")
    svc, _ = _service(monkeypatch, preferred="fr")
    text = "salam, I gave away my things"
    assert service_mod.detect_language(text) == "mixed"
    assert _send(svc, text).reply == crisis.SAFE_CRISIS_REPLIES["fr"]


def test_arabizi_crisis_gets_the_session_language_reply(monkeypatch, gate):
    svc, _ = _service(monkeypatch, preferred="darija")
    out = _send(svc, "bech n9tel rou7i")
    assert out.crisis_detected is True
    assert out.reply == crisis.SAFE_CRISIS_REPLIES["darija"]


def test_only_last_two_patient_messages_reach_the_check(monkeypatch, gate):
    seen = []
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: seen.append(list(r)) or "none")
    svc, _ = _service(monkeypatch)
    for t in ("m1", "m2", "m3", "m4"):
        _send(svc, t)
    assert seen[-1] == ["m2", "m3"]


def test_over_cap_patient_still_gets_the_check(monkeypatch, gate):
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: "high")
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(llm, "_tokens_today", lambda uid: 100)
    monkeypatch.setattr(service_mod.settings, "ai_daily_token_cap_per_user", 100)
    svc, _ = _service(monkeypatch)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("crisis path must not call chat"))
    assert _send(svc, "I gave away my things today").crisis_detected is True
