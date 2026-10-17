"""Patient episodic memory in pgvector: FastAPI's PgPatientMemoryStore against the migrated Django table.

Users are created through the ORM and COMMITTED (FastAPI's pool uses its own connections) and deleted
on teardown, which cascades to their memory rows.
"""
from __future__ import annotations

import time
import uuid

import pytest
from django.contrib.auth import get_user_model

from core import llm
from core.config import settings
from psychology import knowledge_ingestion
from psychology.models import EMBEDDING_DIMENSIONS, PatientMemory
from psychology.patient_memory import PgPatientMemoryStore

User = get_user_model()
DAY = 86400.0


def _unit(i: int) -> list[float]:
    vec = [0.0] * EMBEDDING_DIMENSIONS
    vec[i] = 1.0
    return vec


@pytest.fixture
def users(pg_pool):
    prefix = f"vecmem_{uuid.uuid4().hex[:8]}_"
    try:
        yield [User.objects.create_user(username=f"{prefix}{n}", password=None, role="patient") for n in "abc"]
    finally:
        User.objects.filter(username__startswith=prefix).delete()


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(knowledge_ingestion, "_kb_singleton", None)
    monkeypatch.setattr(llm, "embed", lambda texts, *, user_id, feature: [_unit(0) for _ in texts])
    return PgPatientMemoryStore()


def test_patient_isolation(users, store):
    a, b, empty = users
    store.append(a.pk, "alpha memory")
    store.append(b.pk, "beta memory")
    assert store.search_by_message(a.pk, "anything", 5) == ["alpha memory"]
    assert store.top(a.pk, 5) == ["alpha memory"]
    assert store.search_by_message(b.pk, "anything", 5) == ["beta memory"]
    assert store.search_by_message(empty.pk, "anything", 5) == []
    assert store.top(empty.pk, 5) == []


def test_unknown_patient_id_is_swallowed(users, store):
    missing = max(u.pk for u in users) + 100000
    store.append(missing, "orphan memory")
    assert PatientMemory.objects.filter(patient_id=missing).count() == 0


def test_user_delete_cascades(users, store):
    a, b, _ = users
    store.append(a.pk, "alpha memory")
    store.append(b.pk, "beta memory")
    a.delete()
    assert PatientMemory.objects.filter(patient_id=a.pk).count() == 0
    assert PatientMemory.objects.filter(patient_id=b.pk).count() == 1


def test_recency_and_clinical_boost_ordering(users, store):
    a, _, _ = users
    now = time.time()
    store.append(a.pk, "old plain", metadata={"created_at": now - 200 * DAY})
    store.append(a.pk, "new plain", metadata={"created_at": now})
    assert store.search_by_message(a.pk, "q", 2) == ["new plain", "old plain"]

    store.append(a.pk, "old clinical", metadata={"created_at": now - 200 * DAY, "clinical_flag": True})
    out = store.search_by_message(a.pk, "q", 3)
    assert out.index("old clinical") < out.index("old plain")


def test_none_metadata_values_still_store_the_row(users, store):
    a, _, _ = users
    store.append(a.pk, "note", metadata={"emotion_at_time": None, "session_ended_at": "2026-01-02T03:04:05Z"})
    row = PatientMemory.objects.get(patient_id=a.pk)
    assert row.emotion_at_time == "" and row.session_ended_at is not None


def test_wrong_length_query_vector_falls_back_to_top(users, store, monkeypatch):
    a, b, _ = users
    store.append(a.pk, "alpha memory")
    store.append(b.pk, "beta memory")
    # pgvector rejects the dimension mismatch only when it compares against a row, so the patient needs one.
    monkeypatch.setattr(llm, "embed", lambda texts, *, user_id, feature: [[0.1] * 384 for _ in texts])
    assert store.search_by_message(a.pk, "query", 3) == store.top(a.pk, 3) == ["alpha memory"]
    store.append(a.pk, "never stored")
    assert PatientMemory.objects.filter(patient_id=a.pk).count() == 1


@pytest.mark.parametrize("table", ["psychology_patientmemory", "psychology_knowledgechunk"])
def test_embedding_dimensions_match_the_migrated_column(pg_pool, table):
    with pg_pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = %s::regclass AND attname = 'embedding'",
            (table,),
        )
        assert cur.fetchone()[0] == f"vector({settings.embedding_dimensions})"


def test_embedding_dimensions_match_the_model_constant():
    assert settings.embedding_dimensions == EMBEDDING_DIMENSIONS
