"""The CBT/psychoeducation knowledge base in pgvector (psychology_knowledgechunk, a Django-owned
table): ingestion from curated markdown and PDFs, chunking, embedding through the LLM gateway, and search.

reindex_sources upserts every chunk and then deletes chunks whose key is no longer in the sources, so the
table always mirrors the current sources once the embeddings succeed. Search is an exact cosine scan
(1 - (embedding <=> query)) with no vector index, filtered by language and freshness, then reranked in
Python. get_knowledge_base returns the process-wide instance.
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from typing import Any, Iterable

from core import llm
from core.config import settings
from core.db import get_connection_pool
from core.vectors import vector_literal
from psychology.chunking import chunk_manifest_stub, chunk_sanadi_kb_markdown
from psychology.kb_retrieval import coerce_mental_state_for_kb, preferred_sanadi_topics_for_mental_state
from psychology.schemas import MentalState
from psychology.pdf_kb import (
    SANADI_KB_MARKDOWN,
    resolve_psychology_data_dir,
    resolve_sanadi_kb_markdown_path,
    sanadi_kb_document_meta,
    stable_chunk_key,
)

logger = logging.getLogger(__name__)


def _coerce_int(raw: Any, *, default: int = -1) -> int:
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip().lstrip("-").isdigit():
        return int(raw.strip())
    return default


def _parse_ts(raw: str | None) -> datetime | None:
    """ISO-8601 to an aware datetime; unparseable input is logged and treated as no bound."""
    if not raw or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        logger.warning("KB search ignored an unparseable min_ingested_at")
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class KnowledgeSource:
    name: str
    category: str
    url: str
    notes: str
    language: str = "en"


SOURCES: list[KnowledgeSource] = [
    KnowledgeSource(
        name="Beck Institute CBT Resources",
        category="cbt_scripts",
        url="https://www.beckinstitute.org/",
        notes="Thought records, cognitive restructuring, behavioral activation.",
    ),
    KnowledgeSource(
        name="NHS IAPT CBT Manuals",
        category="cbt_scripts",
        url="https://www.england.nhs.uk/mental-health/adults/iapt/",
        notes="Structured step-by-step low-intensity CBT protocols.",
    ),
    KnowledgeSource(
        name="ADA Standards of Care Section 5",
        category="ada_guidelines",
        url="https://diabetesjournals.org/care",
        notes="Psychosocial assessment and diabetes distress guidance.",
    ),
    KnowledgeSource(
        name="UCSF DDS17",
        category="distress_scales",
        url="https://diabetesscale.org/",
        notes="Validated diabetes distress instrument.",
    ),
    KnowledgeSource(
        name="PAID Scale",
        category="distress_scales",
        url="https://www.joslin.org/",
        notes="Problem Areas in Diabetes assessment references.",
    ),
    KnowledgeSource(
        name="AFFORTHECC TCC",
        category="french_clinical",
        url="https://www.afforthecc.org/",
        notes="Native French CBT clinical handouts.",
        language="fr",
    ),
    KnowledgeSource(
        name="Federation Francaise des Diabetiques",
        category="french_clinical",
        url="https://www.federationdesdiabetiques.org/",
        notes="French diabetes psychoeducation and emotional support content.",
        language="fr",
    ),
    KnowledgeSource(
        name="HAS Psychosocial Guidance",
        category="french_clinical",
        url="https://www.has-sante.fr/",
        notes="French psychosocial care recommendations.",
        language="fr",
    ),
]


def build_ingestion_manifest(sources: Iterable[KnowledgeSource] = SOURCES) -> list[dict[str, str]]:
    manifest: list[dict[str, str]] = []
    for source in sources:
        manifest.append(
            {
                "name": source.name,
                "category": source.category,
                "url": source.url,
                "language": source.language,
                "notes": source.notes,
            }
        )
    root = resolve_psychology_data_dir()
    if root is not None:
        sanadi_md = resolve_sanadi_kb_markdown_path()
        if sanadi_md is not None:
            rel = sanadi_md.relative_to(root).as_posix()
            manifest.append(
                {
                    "name": "Sanadi Clinical Knowledge Base (markdown)",
                    "category": "sanadi_clinical_kb",
                    "url": f"local:{rel}",
                    "language": "en",
                    "notes": "Curated Sanadi RAG corpus: chunked and embedded from this file on reindex.",
                }
            )
        else:
            manifest.append(
                {
                    "name": "Sanadi Clinical Knowledge Base (markdown)",
                    "category": "sanadi_clinical_kb",
                    "url": "",
                    "language": "en",
                    "notes": (
                        f"No document KB indexed until `{SANADI_KB_MARKDOWN}` exists under the "
                        "configured psychology data directory."
                    ),
                }
            )
    return manifest


def _payload_freshness_fields() -> dict[str, Any]:
    return {
        "ingested_at": datetime.now(timezone.utc).isoformat(),
        "source_version": settings.psychology_kb_source_version,
    }


def _maybe_write_reindex_audit(indexed_chunks: int) -> None:
    try:
        audit_path = Path(__file__).resolve().parents[1] / "tmp" / "psychology_embed_audit.json"
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(
            json.dumps(
                {
                    "last_reindex_at": datetime.now(timezone.utc).isoformat(),
                    "source_version": settings.psychology_kb_source_version,
                    "indexed_chunks": indexed_chunks,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        logger.debug("psychology KB reindex audit write skipped", exc_info=True)


class KnowledgeBase:
    def __init__(self) -> None:
        self.vector_size = settings.embedding_dimensions
        self._search_latencies_ms: deque[float] = deque(maxlen=200)

    @property
    def enabled(self) -> bool:
        return get_connection_pool() is not None

    def reindex_sources(self) -> dict[str, Any]:
        """
        Upsert manifest stubs plus chunks from `psychology data/sanadi_knowledge_base.md`.

        Reads UTF-8 markdown and embeds section-aligned chunks. If the file is absent, only
        manifest stubs are indexed (log warning). IO errors propagate.
        """
        empty: dict[str, Any] = {
            "indexed_chunks": 0,
            "manifest_chunks": 0,
            "pdf_chunks": 0,
            "pdf_files_seen": 0,
            "pdf_files_indexed": 0,
            "sanadi_md_chunks": 0,
            "sanadi_kb_markdown_used": False,
        }
        pool = get_connection_pool()
        if pool is None:
            return empty
        try:
            # (key, text, payload) specs; embedded together below. Indexing uses llm.embed directly so a
            # gateway failure aborts the rebuild before the table is touched, instead of storing hash vectors.
            manifest_specs: list[tuple[Any, str, dict[str, Any]]] = []
            for source in SOURCES:
                content = f"{source.name}. {source.notes}. Source: {source.url}"
                for chunk in chunk_manifest_stub(content):
                    manifest_specs.append(
                        (
                            stable_chunk_key("manifest_stub", source.name, chunk),
                            chunk,
                            {
                                "source": source.name,
                                "category": source.category,
                                "url": source.url,
                                "language": source.language,
                                "text": chunk,
                                "content_kind": "manifest_stub",
                                **_payload_freshness_fields(),
                            },
                        )
                    )

            pdf_specs: list[tuple[Any, str, dict[str, Any]]] = []
            pdf_files_indexed = 0
            sanadi_md_chunks = 0
            sanadi_kb_markdown_used = False
            data_root = resolve_psychology_data_dir()
            sanadi_path = resolve_sanadi_kb_markdown_path()
            if sanadi_path is not None and data_root is not None:
                raw_md = sanadi_path.read_text(encoding="utf-8")
                if raw_md.strip():
                    sanadi_kb_markdown_used = True
                    rel = sanadi_path.relative_to(data_root).as_posix()
                    meta = sanadi_kb_document_meta(rel)
                    for item in chunk_sanadi_kb_markdown(
                        raw_md,
                        max_piece_chars=settings.psychology_kb_sanadi_max_section_chars,
                        markdown_pack_size=settings.psychology_kb_sanadi_markdown_pack_chars,
                    ):
                        chunk = str(item.get("text", "")).strip()
                        if not chunk:
                            continue
                        cid = str(item.get("chunk_id", "") or "").strip()
                        sec_idx = item.get("section_index")
                        topic_raw = item.get("sanadi_topic")
                        payload = {
                            **meta,
                            "text": chunk,
                            "chunk_id": cid,
                            "content_kind": "sanadi_preamble" if cid == "SANADI_PREAMBLE" else "sanadi_section",
                            "sanadi_topic": str(topic_raw).strip()
                            if topic_raw is not None and str(topic_raw).strip()
                            else "general",
                            "section_index": _coerce_int(sec_idx, default=-1),
                        }
                        st = item.get("section_title")
                        if isinstance(st, str) and st.strip():
                            payload["section_title"] = st.strip()
                        instrument_raw = item.get("instrument")
                        if instrument_raw is not None and str(instrument_raw).strip():
                            payload["instrument"] = str(instrument_raw).strip()
                        content_type_raw = item.get("content_type")
                        payload["content_type"] = (
                            str(content_type_raw).strip()
                            if content_type_raw is not None and str(content_type_raw).strip()
                            else "general"
                        )
                        pdf_specs.append(
                            (
                                stable_chunk_key("sanadi_md", rel, cid, chunk),
                                chunk,
                                {**payload, **_payload_freshness_fields()},
                            )
                        )
                        sanadi_md_chunks += 1
                    if sanadi_md_chunks:
                        pdf_files_indexed = 1
                else:
                    logger.warning("Sanadi KB markdown is empty: %s", sanadi_path)
            elif data_root is not None:
                logger.warning(
                    "Sanadi KB markdown not found under psychology data dir "
                    "(expected `%s`): document KB not reindexed; manifest stubs only.",
                    SANADI_KB_MARKDOWN,
                )

            specs = manifest_specs + pdf_specs
            vectors = (
                llm.embed([text for _, text, _ in specs], user_id=None, feature="kb_embed") if specs else []
            )
            manifest_count = len(manifest_specs)
            keys = [key for key, _, _ in specs]
            # One transaction: upsert every chunk, then prune rows that are no longer in the source.
            with pool.connection() as conn, conn.cursor() as cur:
                for (key, _, pl), vec in zip(specs, vectors, strict=True):
                    cur.execute(
                        """
                        INSERT INTO psychology_knowledgechunk
                        (chunk_key, text, embedding, source, category, url, language, content_kind, chunk_id,
                        sanadi_topic, section_index, section_title, instrument, content_type, source_version,
                        ingested_at)
                        VALUES (%s, %s, %s::vector, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (chunk_key) DO UPDATE SET
                        text = EXCLUDED.text, embedding = EXCLUDED.embedding, source = EXCLUDED.source,
                        category = EXCLUDED.category, url = EXCLUDED.url, language = EXCLUDED.language,
                        content_kind = EXCLUDED.content_kind, chunk_id = EXCLUDED.chunk_id,
                        sanadi_topic = EXCLUDED.sanadi_topic, section_index = EXCLUDED.section_index,
                        section_title = EXCLUDED.section_title, instrument = EXCLUDED.instrument,
                        content_type = EXCLUDED.content_type, source_version = EXCLUDED.source_version,
                        ingested_at = EXCLUDED.ingested_at
                        """,
                        (
                            key,
                            pl["text"],
                            vector_literal(vec),
                            # NOT NULL text columns: a missing value must be "", never NULL.
                            pl.get("source") or "",
                            pl.get("category") or "",
                            pl.get("url") or "",
                            pl.get("language") or "en",
                            pl.get("content_kind") or "",
                            pl.get("chunk_id") or "",
                            pl.get("sanadi_topic") or "",
                            _coerce_int(pl.get("section_index"), default=-1),
                            pl.get("section_title") or "",
                            pl.get("instrument") or "",
                            pl.get("content_type") or "",
                            pl.get("source_version") or "",
                            pl["ingested_at"],
                        ),
                    )
                cur.execute("DELETE FROM psychology_knowledgechunk WHERE NOT (chunk_key = ANY(%s))", (keys,))
            _maybe_write_reindex_audit(len(specs))

            return {
                "indexed_chunks": len(specs),
                "manifest_chunks": manifest_count,
                "pdf_chunks": len(pdf_specs),
                "pdf_files_seen": 1 if sanadi_kb_markdown_used else 0,
                "pdf_files_indexed": pdf_files_indexed,
                "sanadi_md_chunks": sanadi_md_chunks,
                "sanadi_kb_markdown_used": sanadi_kb_markdown_used,
                "sanadi_kb_file": SANADI_KB_MARKDOWN if sanadi_kb_markdown_used else None,
                "source_version": settings.psychology_kb_source_version,
            }
        except Exception as exc:
            logger.warning("KB reindex failed: %s", type(exc).__name__)
            return empty

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        return set(re.findall(r"[a-z0-9]{3,}", text.lower()))

    @staticmethod
    def _dedupe_key(payload: dict[str, Any]) -> str:
        text = str(payload.get("text", "")).strip().lower()
        text = re.sub(r"\s+", " ", text)
        return text[:300]

    @staticmethod
    def _category_priority(category: str) -> float:
        cat = category.lower()
        if cat in {"ada_guidelines", "distress_scales", "sanadi_clinical_kb"}:
            return 0.08
        if cat in {"cbt_scripts", "french_clinical"}:
            return 0.05
        return 0.0

    @staticmethod
    def _kb_freshness_tag(payload: dict[str, Any]) -> str:
        expected = settings.psychology_kb_source_version.strip()
        sv = str(payload.get("source_version") or "").strip()
        if not sv:
            return "unknown"
        if expected and sv == expected:
            return "current"
        if expected:
            return "stale"
        return "unknown"

    def _rerank_hits(
        self,
        query: str,
        hits: list[Any],
        final_limit: int,
        *,
        mental_state_normalized: MentalState | None = None,
    ) -> list[dict[str, Any]]:
        w_vec = settings.psychology_kb_rerank_vector_weight
        w_lex = settings.psychology_kb_rerank_lexical_weight
        w_cat = settings.psychology_kb_rerank_category_weight
        q_tokens = self._tokenize(query)
        preferred_topics = preferred_sanadi_topics_for_mental_state(mental_state_normalized)
        topic_boost = settings.psychology_kb_mental_state_topic_boost
        ranked: list[tuple[float, dict[str, Any]]] = []
        seen: set[str] = set()
        for hit in hits:
            payload = dict(hit.payload or {})
            text = str(payload.get("text", "")).strip()
            if not text:
                continue
            dedupe = self._dedupe_key(payload)
            if dedupe in seen:
                continue
            seen.add(dedupe)
            d_tokens = self._tokenize(text)
            lexical = 0.0
            if q_tokens and d_tokens:
                lexical = len(q_tokens.intersection(d_tokens)) / max(1, len(q_tokens))
            # Cosine similarity is our current neural relevance proxy.
            vector_score = float(getattr(hit, "score", 0.0) or 0.0)
            category = str(payload.get("category", ""))
            category_raw = self._category_priority(category)
            # Normalize category bonus to [0, 1] so weighted blend remains interpretable.
            category_norm = min(1.0, max(0.0, category_raw / 0.08))
            score = (w_vec * vector_score) + (w_lex * lexical) + (w_cat * category_norm)
            ck = str(payload.get("content_kind") or "").strip()
            if ck == "manifest_stub":
                score *= settings.psychology_kb_manifest_stub_rerank_multiplier
            if preferred_topics:
                sanadi_topic = str(payload.get("sanadi_topic") or "").strip()
                if sanadi_topic and sanadi_topic in preferred_topics:
                    score *= topic_boost
            if str(payload.get("chunk_id")) == "SANADI_PREAMBLE" or ck == "sanadi_preamble":
                score *= settings.psychology_kb_preamble_rerank_multiplier
            ranked.append((score, payload))
        ranked.sort(key=lambda x: x[0], reverse=True)
        out: list[dict[str, Any]] = []
        for score, payload in ranked[:final_limit]:
            out.append(
                {
                    "source": str(payload.get("source", "")),
                    "category": str(payload.get("category", "")),
                    "language": str(payload.get("language", "")),
                    "text": str(payload.get("text", "")),
                    "relevance_score": round(score, 6),
                    "chunk_id": str(payload.get("chunk_id", "")),
                    "sanadi_topic": str(payload.get("sanadi_topic", "")),
                    "section_index": _coerce_int(payload.get("section_index"), default=-1),
                    "content_kind": str(payload.get("content_kind", "")),
                    "instrument": str(payload.get("instrument")) if payload.get("instrument") else None,
                    "content_type": str(payload.get("content_type", "")),
                    "ingested_at": str(payload.get("ingested_at", "")),
                    "source_version": str(payload.get("source_version", "")),
                    "kb_freshness": self._kb_freshness_tag(payload),
                }
            )
        return out

    def search(
        self,
        query: str,
        language: str | None = None,
        limit: int = 3,
        *,
        source_version: str | None = None,
        min_ingested_at_iso: str | None = None,
        mental_state: MentalState | str | None = None,
        user_id: int | None = None,
    ) -> list[dict[str, Any]]:
        pool = get_connection_pool()
        if pool is None or not query.strip():
            return []
        started = time.perf_counter()
        try:
            lang = language if not settings.psychology_kb_english_only and language and language != "mixed" else None
            version = source_version.strip() if source_version and source_version.strip() else None
            min_at = _parse_ts(min_ingested_at_iso)
            recall = max(settings.psychology_kb_recall_limit, limit * 4)
            literal = vector_literal(self._embed_text(query, user_id=user_id))
            with pool.connection() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT source, category, url, language, text, content_kind, chunk_id, sanadi_topic,
                    section_index, section_title, instrument, content_type, source_version, ingested_at,
                    1 - (embedding <=> %(q)s::vector) AS score
                    FROM psychology_knowledgechunk
                    WHERE (%(lang)s::text IS NULL OR language IN (%(lang)s::text, 'en'))
                    AND (%(version)s::text IS NULL OR source_version = %(version)s::text)
                    AND (%(min_at)s::timestamptz IS NULL OR ingested_at >= %(min_at)s::timestamptz)
                    ORDER BY embedding <=> %(q)s::vector
                    LIMIT %(recall)s
                    """,
                    {"q": literal, "lang": lang, "version": version, "min_at": min_at, "recall": recall},
                )
                rows = cur.fetchall()
            keys = (
                "source", "category", "url", "language", "text", "content_kind", "chunk_id", "sanadi_topic",
                "section_index", "section_title", "instrument", "content_type", "source_version", "ingested_at",
            )
            hits = []
            for *values, score in rows:
                payload = dict(zip(keys, values))
                payload["ingested_at"] = payload["ingested_at"].isoformat()
                hits.append(SimpleNamespace(payload=payload, score=score))
            cap = settings.psychology_kb_final_limit_cap
            final_limit = min(max(limit, 1), cap)
            ms_norm = coerce_mental_state_for_kb(mental_state)
            return self._rerank_hits(query, hits, final_limit, mental_state_normalized=ms_norm)
        except llm.AIQuotaExceeded:
            raise
        except Exception as exc:  # log the type only: the query is patient text
            logger.warning("KB search failed: %s", type(exc).__name__)
            return []
        finally:
            self._search_latencies_ms.append((time.perf_counter() - started) * 1000.0)

    def health_status(self) -> dict[str, Any]:
        audit_path = Path(__file__).resolve().parents[1] / "tmp" / "psychology_embed_audit.json"
        last_ingestion_at: str | None = None
        if audit_path.exists():
            last_ingestion_at = datetime.fromtimestamp(audit_path.stat().st_mtime, tz=timezone.utc).isoformat()

        chunk_count = 0
        pool = get_connection_pool()
        if pool is not None:
            try:
                with pool.connection() as conn, conn.cursor() as cur:
                    cur.execute("SELECT count(*) FROM psychology_knowledgechunk")
                    chunk_count = int(cur.fetchone()[0])
            except Exception as exc:
                logger.warning("KB chunk count failed: %s", type(exc).__name__)

        p50 = round(median(self._search_latencies_ms), 2) if self._search_latencies_ms else None
        return {
            "kb_ready": self.enabled,
            "chunk_count": chunk_count,
            "last_ingestion_timestamp": last_ingestion_at,
            "retrieval_latency_ms_p50": p50,
            "language_filter_enabled": not settings.psychology_kb_english_only,
            "configured_source_version": settings.psychology_kb_source_version,
            "rerank_weights": {
                "vector": settings.psychology_kb_rerank_vector_weight,
                "lexical": settings.psychology_kb_rerank_lexical_weight,
                "category": settings.psychology_kb_rerank_category_weight,
                "manifest_stub_multiplier": settings.psychology_kb_manifest_stub_rerank_multiplier,
                "mental_state_topic_boost": settings.psychology_kb_mental_state_topic_boost,
            },
            "retrieval_bounds": {
                "recall_floor": settings.psychology_kb_recall_limit,
                "final_cap": settings.psychology_kb_final_limit_cap,
                "session_limit_min": settings.psychology_kb_limit_min,
                "session_limit_max": settings.psychology_kb_limit_max,
            },
            "sanadi_chunking": {
                "max_section_chars": settings.psychology_kb_sanadi_max_section_chars,
                "markdown_pack_chars": settings.psychology_kb_sanadi_markdown_pack_chars,
                "preamble_rerank_multiplier": settings.psychology_kb_preamble_rerank_multiplier,
            },
        }

    def _embed_text(self, text: str, user_id: int | None = None) -> list[float]:
        try:
            return llm.embed([text], user_id=user_id, feature="kb_embed")[0]
        except llm.AIUnavailable as exc:
            logger.warning("Embedding gateway unavailable; using hash fallback vector: %s", exc)
            return self._fallback_embed_text(text, size=self.vector_size)

    def _fallback_embed_text(self, text: str, size: int) -> list[float]:
        # Deterministic fallback embeddings keep retrieval operational if model load fails.
        import hashlib

        vec = [0.0] * max(1, int(size))
        for token in text.lower().split():
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % len(vec)
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = sum(x * x for x in vec) ** 0.5
        if norm == 0:
            return vec
        return [x / norm for x in vec]


_kb_singleton: KnowledgeBase | None = None


def get_knowledge_base() -> KnowledgeBase:
    global _kb_singleton
    if _kb_singleton is None:
        _kb_singleton = KnowledgeBase()
    return _kb_singleton
