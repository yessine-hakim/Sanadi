"""Per-patient episodic memory in pgvector (psychology_patientmemory, a Django-owned table whose rows
cascade-delete with the patient): PgPatientMemoryStore adds, lists and searches memories with an exact
cosine scan, scored by psychology.memory_scoring.

Every query filters on patient_id, so a search never returns another patient's rows. build_memory_store
returns the Postgres store when a DB pool exists, otherwise the in-process InMemoryMemoryStore.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from core.config import settings
from core.db import get_connection_pool
from core.vectors import vector_literal
from psychology.memory_scoring import (
    MemoryScoreParams,
    cosine_hit_score,
    fuse_memory_scores,
    payload_age_days,
)
from psychology.storage import InMemoryMemoryStore, MemoryStore

logger = logging.getLogger(__name__)


def _memory_score_params() -> MemoryScoreParams:
    return MemoryScoreParams(
        decay_half_life_days=float(settings.psychology_memory_decay_half_life_days),
        decay_floor=float(settings.psychology_memory_decay_floor),
        clinical_boost=float(settings.psychology_memory_clinical_boost),
        recency_weight=float(settings.psychology_memory_recency_weight),
        recency_scale_days=float(settings.psychology_memory_recency_scale_days),
    )


def _parse_ts(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _clinical(raw: Any) -> bool:
    if isinstance(raw, str):
        return raw.lower() in ("1", "true", "yes")
    return bool(raw)


class PgPatientMemoryStore(MemoryStore):
    """Per-patient episodic memory in Postgres (pgvector): vector search + temporal decay + clinical boost."""

    def __init__(self) -> None:
        self._kb_embed = None
        self._vector_size = settings.embedding_dimensions

    def _attach_embedder(self) -> None:
        try:
            from psychology.knowledge_ingestion import get_knowledge_base

            kb = get_knowledge_base()
            self._kb_embed = kb
            self._vector_size = kb.vector_size
        except Exception:
            self._kb_embed = None

    def _vector(self, text: str, user_id: int | None = None) -> list[float]:
        if self._kb_embed is None:
            self._attach_embedder()
        if self._kb_embed is not None:
            return self._kb_embed._embed_text(text, user_id=user_id)  # noqa: SLF001
        return [0.0] * self._vector_size

    def append(self, patient_id: int, text: str, *, metadata: dict | None = None) -> None:
        pool = get_connection_pool()
        if pool is None:
            return
        meta = dict(metadata) if isinstance(metadata, dict) else {}
        try:
            params = (
                patient_id,
                text[:8000],
                vector_literal(self._vector(text, user_id=patient_id or None)),
                float(meta.get("created_at", time.time())),
                # NOT NULL text columns: None (e.g. an empty emotion) must become "", not NULL.
                meta.get("session_id") or "",
                meta.get("session_number"),
                _parse_ts(meta.get("session_ended_at")),
                meta.get("memory_type") or "",
                meta.get("emotion_at_time") or "",
                meta.get("distress_score"),
                _clinical(meta.get("clinical_flag")),
                meta.get("superseded_by_session_id") or "",
            )
            with pool.connection() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO psychology_patientmemory
                    (patient_id, text, embedding, created_at, session_id, session_number, session_ended_at,
                    memory_type, emotion_at_time, distress_score, clinical_flag, superseded_by_session_id)
                    VALUES (%s, %s, %s::vector, to_timestamp(%s), %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    params,
                )
        except Exception as exc:  # never fail a therapy turn; log the type only (no patient text)
            logger.warning("Patient memory insert failed: %s", type(exc).__name__)

    def top(self, patient_id: int, limit: int) -> list[str]:
        pool = get_connection_pool()
        if pool is None:
            return []
        try:
            with pool.connection() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT text FROM psychology_patientmemory
                    WHERE patient_id = %s
                    ORDER BY created_at DESC
                    LIMIT 40
                    """,
                    (patient_id,),
                )
                rows = cur.fetchall()
        except Exception as exc:
            logger.warning("Patient memory top failed: %s", type(exc).__name__)
            return []
        return [t for (raw,) in rows if (t := str(raw or "").strip())][:limit]

    def search_by_message(
        self,
        patient_id: int,
        query_text: str,
        limit: int,
        *,
        recency_boost: bool = True,
    ) -> list[str]:
        q = (query_text or "").strip()
        if not q:
            return self.top(patient_id, limit)
        pool = get_connection_pool()
        if pool is None:
            return []
        recall = max(int(settings.psychology_memory_recall_limit), limit * 3)
        query_vector = self._vector(q, user_id=patient_id or None)

        hits: list[Any] = []
        try:
            literal = vector_literal(query_vector)
            with pool.connection() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT text, 1 - (embedding <=> %s::vector) AS score, EXTRACT(EPOCH FROM created_at)::float8,
                    session_id, session_number, session_ended_at, memory_type, emotion_at_time,
                    distress_score, clinical_flag, superseded_by_session_id
                    FROM psychology_patientmemory
                    WHERE patient_id = %s
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (literal, patient_id, literal, recall),
                )
                rows = cur.fetchall()
            for text, score, created, sid, snum, ended, mtype, emo, distress, clin, sup in rows:
                payload = {
                    "patient_id": patient_id,
                    "text": text,
                    "created_at": created,
                    "session_id": sid,
                    "session_number": snum,
                    "session_ended_at": ended.isoformat() if ended else None,
                    "memory_type": mtype,
                    "emotion_at_time": emo,
                    "distress_score": distress,
                    "clinical_flag": clin,
                    "superseded_by_session_id": sup,
                }
                hits.append(SimpleNamespace(score=score, payload=payload))
        except Exception as exc:
            logger.warning("Patient memory search failed: %s", type(exc).__name__)
            return self.top(patient_id, limit)

        params = _memory_score_params()
        now_ts = time.time()
        scored: list[tuple[float, str]] = []
        for hit in hits:
            payload = hit.payload or {}
            if int(payload.get("patient_id", -1)) != patient_id:
                continue
            text = str(payload.get("text", "")).strip()
            if not text:
                continue
            similarity = cosine_hit_score(hit)
            age_d = payload_age_days(payload, now_ts=now_ts)
            clinical = bool(payload.get("clinical_flag", False))
            fuse = fuse_memory_scores(
                similarity,
                age_d,
                clinical_flag=clinical,
                params=params,
                recency_boost_enabled=recency_boost,
            )
            scored.append((fuse, text))

        scored.sort(key=lambda x: x[0], reverse=True)
        out: list[str] = []
        seen: set[str] = set()
        for _, t in scored:
            if t in seen:
                continue
            seen.add(t)
            out.append(t)
            if len(out) >= limit:
                break
        if len(out) < limit:
            for t in self.top(patient_id, limit):
                if t not in seen:
                    seen.add(t)
                    out.append(t)
                if len(out) >= limit:
                    break
        return out[:limit]


def build_memory_store() -> MemoryStore:
    if get_connection_pool() is None:
        return InMemoryMemoryStore()
    return PgPatientMemoryStore()
