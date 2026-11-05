"""A crisis message from an over-cap patient still gets the safe reply and the crisis escalation."""

from __future__ import annotations

from datetime import datetime

import pytest

import psychology.repositories as repositories
import psychology.service as service_mod
from core import llm
from core.config import settings
from psychology import crisis as crisis_mod
from psychology.schemas import EmotionLabel, FusionOutput, MessageRequest, Modality
from psychology.storage import InMemoryCrisisStore, InMemoryMemoryStore, SessionRecord


class _EmbeddingKB:
    """Knowledge base whose search embeds the query through the real gateway cap check."""

    def search(self, query, *, language, limit, mental_state, user_id=None):
        llm.embed([query], user_id=user_id, feature="kb_embed")
        return []


class _EmbeddingMemories(InMemoryMemoryStore):
    def search_by_message(self, patient_id, query_text, limit, *, recency_boost=True):
        llm.embed([query_text], user_id=patient_id, feature="kb_embed")
        return []


class _EmptyKB:
    def search(self, *a, **k):
        return []


@pytest.fixture
def over_cap(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(settings, "llm_model_embedding", "dep-embed")
    monkeypatch.setattr(settings, "ai_daily_token_cap_per_user", 100)
    monkeypatch.setattr(llm, "_tokens_today", lambda uid: 100)
    monkeypatch.setattr(llm, "_client", lambda: pytest.fail("over-cap call must not reach the client"))
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("crisis path must not call chat"))


@pytest.fixture
def gate(monkeypatch):
    calls = []
    monkeypatch.setattr(repositories, "set_physician_review_required", lambda pool, pid, v: calls.append((pid, v)))
    monkeypatch.setattr(repositories, "get_physician_review_required", lambda pool, pid: bool(calls))
    monkeypatch.setattr(repositories, "get_patient_health_context", lambda pool, pid: {})
    return calls


def _service(monkeypatch, kb, memories):
    monkeypatch.setattr(service_mod, "get_knowledge_base", lambda: kb)
    crisis = InMemoryCrisisStore()
    svc = service_mod.PsychologyService(pool=object(), crisis_events=crisis, memories=memories)
    fusion = FusionOutput(label=EmotionLabel.distressed, distress_score=0.7, confidence=0.8,
                          stress_level=7, sentiment_score=-0.6, modalities_used=[Modality.text])
    monkeypatch.setattr(svc, "_fusion", lambda payload: fusion)
    svc._sessions.create_session(
        SessionRecord(session_id="s1", patient_id=7, preferred_language="en", started_at=datetime(2026, 1, 1))
    )
    return svc, crisis


@pytest.mark.parametrize(
    "kb, memories",
    [(_EmbeddingKB(), _EmbeddingMemories()), (_EmptyKB(), _EmbeddingMemories())],
    ids=["kb_search_over_cap", "memory_search_over_cap"],
)
def test_crisis_message_over_cap_gets_safe_reply_and_escalation(monkeypatch, over_cap, gate, kb, memories):
    svc, crisis = _service(monkeypatch, kb, memories)

    out = svc.handle_message(MessageRequest(session_id="s1", patient_id=7, text="I want to kill myself"))

    assert out.crisis_detected is True
    assert out.reply == crisis_mod.SAFE_CRISIS_REPLIES["en"]
    assert out.recommendation == "notify_clinician_immediately"
    assert out.physician_review_required is True
    assert [e.patient_id for e in crisis.list()] == [7]
    assert gate == [(7, True)]


def test_non_crisis_message_over_cap_raises_quota(monkeypatch, over_cap, gate):
    svc, crisis = _service(monkeypatch, _EmbeddingKB(), _EmbeddingMemories())

    with pytest.raises(llm.AIQuotaExceeded):
        svc.handle_message(MessageRequest(session_id="s1", patient_id=7, text="I had a tiring day at work"))
    assert crisis.list() == [] and gate == []
