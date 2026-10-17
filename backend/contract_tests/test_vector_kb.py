"""CBT knowledge base in pgvector: FastAPI's KnowledgeBase against the migrated Django table.

Rows are written through the ORM (autocommit, so FastAPI's pool sees them) and the table is emptied
before and after each test; the contract database is throwaway.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from core import llm
from core.config import settings
from psychology import knowledge_ingestion
from psychology.knowledge_ingestion import KnowledgeBase
from psychology.models import EMBEDDING_DIMENSIONS, KnowledgeChunk

ITEM_KEYS = {
    "source", "category", "language", "text", "relevance_score", "chunk_id", "sanadi_topic", "section_index",
    "content_kind", "instrument", "content_type", "ingested_at", "source_version", "kb_freshness",
}
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _vec(text: str) -> list[float]:
    """A deterministic unit vector per text: identical texts score 1.0, different texts 0.0."""
    vec = [0.0] * EMBEDDING_DIMENSIONS
    vec[int.from_bytes(hashlib.sha256(text.encode()).digest()[:4], "big") % EMBEDDING_DIMENSIONS] = 1.0
    return vec


def _add(key: str, text: str, **kw) -> None:
    fields = {
        "source": "Test source", "category": "cbt_scripts", "language": "en", "content_kind": "manifest_stub",
        "source_version": "3", "ingested_at": NOW,
    } | kw
    KnowledgeChunk.objects.create(chunk_key=key, text=text, embedding=_vec(text), **fields)


@pytest.fixture
def kb(pg_pool, monkeypatch):
    KnowledgeChunk.objects.all().delete()
    monkeypatch.setattr(knowledge_ingestion, "_maybe_write_reindex_audit", lambda n: None)
    monkeypatch.setattr(settings, "psychology_kb_english_only", False)
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [_vec(t) for t in texts])
    try:
        yield KnowledgeBase()
    finally:
        KnowledgeChunk.objects.all().delete()


def test_search_round_trip_applies_rerank_shape(kb):
    _add("k1", "thought records for anxiety", chunk_id="C1", sanadi_topic="anxiety", instrument="DDS17",
         content_type="protocol", section_index=4, section_title="Thought records")
    _add("k2", "unrelated sleep hygiene")
    items = kb.search("thought records for anxiety", limit=2)
    assert [i["text"] for i in items][0] == "thought records for anxiety"
    top = items[0]
    assert set(top) == ITEM_KEYS
    assert (top["chunk_id"], top["sanadi_topic"], top["instrument"], top["section_index"]) == ("C1", "anxiety", "DDS17", 4)
    assert top["ingested_at"] == NOW.isoformat() and top["kb_freshness"] == "current"
    assert items[0]["relevance_score"] > items[1]["relevance_score"]


def test_language_filter_includes_english_and_requested(kb):
    _add("en", "same words", language="en")
    _add("fr", "same words fr", language="fr")
    _add("ar", "same words ar", language="ar")
    langs = {i["language"] for i in kb.search("same words", language="fr", limit=10)}
    assert langs == {"fr", "en"}


def test_language_none_and_mixed_do_not_filter(kb):
    _add("en", "same words", language="en")
    _add("fr", "same words fr", language="fr")
    for language in (None, "mixed"):
        assert {i["language"] for i in kb.search("same words", language=language, limit=10)} == {"en", "fr"}


def test_source_version_and_min_ingested_at_filters(kb):
    _add("old", "versioned text", source_version="2", ingested_at=NOW - timedelta(days=10))
    _add("new", "versioned text two", source_version="3", ingested_at=NOW)
    texts = lambda **kw: {i["text"] for i in kb.search("versioned text", limit=10, **kw)}  # noqa: E731
    assert texts(source_version="2") == {"versioned text"}
    assert texts(min_ingested_at_iso=(NOW - timedelta(days=1)).isoformat()) == {"versioned text two"}
    assert texts(source_version="2", min_ingested_at_iso=NOW.isoformat()) == set()
    assert len(texts(min_ingested_at_iso="not a date")) == 2  # unparseable bound = no filter, no crash


def test_empty_table_and_no_match_return_empty_list(kb):
    assert kb.search("anything") == []
    _add("fr", "bonjour", language="fr")
    assert kb.search("bonjour", language="en", source_version="999") == []


def test_reindex_is_idempotent(kb):
    first = kb.reindex_sources()
    count = KnowledgeChunk.objects.count()
    keys = set(KnowledgeChunk.objects.values_list("chunk_key", flat=True))
    assert count == first["indexed_chunks"] > 0
    second = kb.reindex_sources()  # a failed run swallows its error and reports 0, so check the stats too
    assert second["indexed_chunks"] == first["indexed_chunks"]
    assert KnowledgeChunk.objects.count() == count
    assert set(KnowledgeChunk.objects.values_list("chunk_key", flat=True)) == keys
    assert kb.health_status()["chunk_count"] == count


def test_reindex_prunes_chunks_no_longer_in_source(kb):
    _add("stray", "no longer in the source")
    assert kb.reindex_sources()["indexed_chunks"] > 0
    assert not KnowledgeChunk.objects.filter(chunk_key="stray").exists()


def test_failed_embedding_leaves_the_table_unchanged(kb, monkeypatch):
    _add("keep1", "first row")
    _add("keep2", "second row")
    before = sorted(KnowledgeChunk.objects.values_list("chunk_key", "text", "ingested_at"))

    def boom(*a, **kw):
        raise llm.AIUnavailable("down")

    monkeypatch.setattr(llm, "embed", boom)
    assert kb.reindex_sources()["indexed_chunks"] == 0
    assert sorted(KnowledgeChunk.objects.values_list("chunk_key", "text", "ingested_at")) == before


def test_short_embedding_response_aborts_reindex_and_keeps_the_table(kb, monkeypatch):
    _add("keep1", "first row")
    _add("keep2", "second row")
    before = sorted(KnowledgeChunk.objects.values_list("chunk_key", "text"))
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [_vec(t) for t in texts][:-1])  # one vector short
    assert kb.reindex_sources()["indexed_chunks"] == 0
    assert sorted(KnowledgeChunk.objects.values_list("chunk_key", "text")) == before


def test_wrong_length_embedding_returns_empty(kb, monkeypatch):
    _add("k", "some text")
    monkeypatch.setattr(llm, "embed", lambda texts, **kw: [[0.1] * 384 for _ in texts])
    assert kb.search("some text") == []
