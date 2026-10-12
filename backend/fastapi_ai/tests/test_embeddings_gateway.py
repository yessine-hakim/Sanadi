from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest

from core import llm
from core.config import settings
from psychology import knowledge_ingestion
from psychology.knowledge_ingestion import QdrantKnowledgeBase
from psychology.patient_memory import QdrantPatientMemoryStore


@pytest.fixture
def kb(monkeypatch):
    monkeypatch.setattr(settings, "qdrant_url", "")  # hermetic: never build a real Qdrant client
    monkeypatch.setattr(settings, "qdrant_vector_size", 1536)
    return QdrantKnowledgeBase()


def _searchable(kb):
    kb.enabled = True
    kb._client = MagicMock()
    kb._client.search.return_value = []
    return kb


def test_embed_text_calls_gateway_and_returns_vector(kb, monkeypatch):
    calls = []

    def fake_embed(texts, *, user_id, feature):
        calls.append((texts, user_id, feature))
        return [[0.5] * 1536]

    monkeypatch.setattr(llm, "embed", fake_embed)
    vec = kb._embed_text("hello", user_id=7)
    assert vec == [0.5] * 1536
    assert calls == [(["hello"], 7, "kb_embed")]


def test_arabic_query_returns_vector_of_configured_size(kb, monkeypatch):
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [[0.1] * 1536 for _ in texts])
    assert len(kb._embed_text("كيفاش نخفض السكر")) == settings.qdrant_vector_size == 1536


def test_falls_back_to_hash_vector_when_unavailable(kb, monkeypatch):
    def boom(*a, **kw):
        raise llm.AIUnavailable("down")

    monkeypatch.setattr(llm, "embed", boom)
    vec = kb._embed_text("3andi stress barcha")
    assert vec == kb._fallback_embed_text("3andi stress barcha", size=1536)
    assert len(vec) == 1536


def test_quota_exceeded_propagates_from_embed_and_search(kb, monkeypatch):
    def boom(*a, **kw):
        raise llm.AIQuotaExceeded("cap")

    monkeypatch.setattr(llm, "embed", boom)
    with pytest.raises(llm.AIQuotaExceeded):
        kb._embed_text("x", user_id=3)
    with pytest.raises(llm.AIQuotaExceeded):
        _searchable(kb).search("x", user_id=3)


def test_stale_collection_size_logs_error(kb, monkeypatch, caplog):
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [[0.1] * 1536 for _ in texts])
    _searchable(kb)
    monkeypatch.setattr(kb, "_collection_vector_size", lambda: 384)
    with caplog.at_level(logging.ERROR):
        kb.search("diabetes")
    msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert any("384" in m and "1536" in m and "python scripts/embed_psychology_qdrant.py" in m and "clear_patient_memory" not in m for m in msgs)
    # still searched, with a vector matching the stale collection (no crash)
    assert len(kb._client.search.call_args.kwargs["query_vector"]) == 384


def test_stale_size_error_not_logged_when_sizes_match(kb, monkeypatch, caplog):
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [[0.1] * 1536 for _ in texts])
    _searchable(kb)
    monkeypatch.setattr(kb, "_collection_vector_size", lambda: 1536)
    with caplog.at_level(logging.ERROR):
        kb.search("diabetes")
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def _indexable(kb, monkeypatch):
    monkeypatch.setattr(knowledge_ingestion, "_maybe_write_reindex_audit", lambda n: None)
    kb.enabled = True
    kb._client = MagicMock()
    return kb


def test_reindex_aborts_without_upsert_when_embeddings_unavailable(kb, monkeypatch):
    def boom(*a, **kw):
        raise llm.AIUnavailable("no embedding deployment")

    monkeypatch.setattr(llm, "embed", boom)
    stats = _indexable(kb, monkeypatch).reindex_sources()
    kb._client.upsert.assert_not_called()
    assert stats["indexed_chunks"] == 0  # embed_psychology_qdrant.py exits 2 on this


def test_reindex_upserts_real_vectors(kb, monkeypatch):
    fake = [0.25] * 1536
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [fake for _ in texts])
    stats = _indexable(kb, monkeypatch).reindex_sources()
    points = kb._client.upsert.call_args.kwargs["points"]
    assert stats["indexed_chunks"] == len(points) > 0
    assert all(p.vector == fake for p in points)


def test_patient_memory_passes_patient_id_to_embed(monkeypatch):
    monkeypatch.setattr(knowledge_ingestion, "_kb_singleton", None)  # restored on teardown; no leak
    seen = []
    monkeypatch.setattr(settings, "qdrant_url", "")
    monkeypatch.setattr(llm, "embed", lambda texts, *, user_id, feature: seen.append(user_id) or [[0.0] * 1536])
    store = QdrantPatientMemoryStore()
    assert len(store._vector("hi", user_id=42)) == 1536
    assert seen == [42]
