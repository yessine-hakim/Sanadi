from __future__ import annotations

import logging
from contextlib import contextmanager

import pytest

from core import llm
from core.config import settings
from core.vectors import vector_literal
from psychology import knowledge_ingestion
from psychology.knowledge_ingestion import KnowledgeBase
from psychology.patient_memory import PgPatientMemoryStore


class FakePool:
    """Records every execute(); optionally raises from execute() to mimic a database error."""

    def __init__(self, error: Exception | None = None):
        self.executed: list[tuple[str, object]] = []
        self.error = error
        self.rows: list[tuple] = []
        pool = self

        class Cursor:
            def execute(self, sql, params=None):
                pool.executed.append((sql, params))
                if pool.error is not None:
                    raise pool.error

            def fetchall(self):
                return pool.rows

            def fetchone(self):
                return (len(pool.rows),)

        @contextmanager
        def cursor():
            yield Cursor()

        class Conn:
            pass

        conn = Conn()
        conn.cursor = cursor
        self._conn = conn

    @contextmanager
    def connection(self):
        yield self._conn


@pytest.fixture
def pool(monkeypatch):
    fake = FakePool()
    monkeypatch.setattr(knowledge_ingestion, "get_connection_pool", lambda: fake)
    return fake


@pytest.fixture
def kb(monkeypatch, pool):
    monkeypatch.setattr(settings, "embedding_dimensions", 1536)
    monkeypatch.setattr(knowledge_ingestion, "_maybe_write_reindex_audit", lambda n: None)
    return KnowledgeBase()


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
    assert len(kb._embed_text("كيفاش نخفض السكر")) == settings.embedding_dimensions == 1536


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
        kb.search("x", user_id=3)


def test_search_returns_empty_for_blank_query_without_touching_the_db(kb, pool, monkeypatch):
    monkeypatch.setattr(llm, "embed", lambda *a, **kw: pytest.fail("blank query must not embed"))
    assert kb.search("   ") == []
    assert pool.executed == []


def test_search_with_wrong_length_embedding_is_logged_and_empty(kb, pool, monkeypatch, caplog):
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [[0.1] * 384 for _ in texts])
    pool.error = ValueError("expected 1536 dimensions, not 384")
    with caplog.at_level(logging.WARNING):
        assert kb.search("diabetes") == []
    assert any("ValueError" in r.getMessage() for r in caplog.records)
    assert not any("1536" in r.getMessage() for r in caplog.records)  # exception type only, never text


def test_reindex_aborts_without_touching_the_table_when_embeddings_unavailable(kb, pool, monkeypatch):
    def boom(*a, **kw):
        raise llm.AIUnavailable("no embedding deployment")

    monkeypatch.setattr(llm, "embed", boom)
    stats = kb.reindex_sources()
    assert pool.executed == []
    assert stats["indexed_chunks"] == 0  # the reindex script exits 2 on this


def test_reindex_aborts_when_the_gateway_returns_fewer_vectors_than_texts(kb, pool, monkeypatch):
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [[0.25] * 1536 for _ in texts][:-1])
    stats = kb.reindex_sources()
    assert not any("DELETE" in sql for sql, _ in pool.executed)  # no prune on partial data
    assert stats["indexed_chunks"] == 0


def test_reindex_writes_the_embedded_vectors(kb, pool, monkeypatch):
    fake = [0.25] * 1536
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [fake for _ in texts])
    stats = kb.reindex_sources()
    inserts = [params for sql, params in pool.executed if "INSERT" in sql]
    assert stats["indexed_chunks"] == len(inserts) > 0
    assert all(vector_literal(fake) in params for params in inserts)
    assert any("DELETE" in sql for sql, _ in pool.executed)


def test_patient_memory_passes_patient_id_to_embed(monkeypatch, pool):
    monkeypatch.setattr(knowledge_ingestion, "_kb_singleton", None)  # restored on teardown; no leak
    seen = []
    monkeypatch.setattr(llm, "embed", lambda texts, *, user_id, feature: seen.append(user_id) or [[0.0] * 1536])
    store = PgPatientMemoryStore()
    assert len(store._vector("hi", user_id=42)) == 1536
    assert seen == [42]
