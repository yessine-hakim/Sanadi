# Vectors in Postgres (phase 5a)

Date: 2026-10-17 · Status: design approved, plan not yet written
Sub-project **5a** of phase 5 of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md). The earlier [brainstorm notes](2026-10-15-data-and-security-hardening-brainstorm.md) stay as history; 5b (asymmetric JWT) and 5c (audit log) are [implemented](2026-10-16-asymmetric-jwt-design.md).

## Goal

The external vector database is removed. The CBT knowledge base and every patient's episodic memory live in Postgres with the `pgvector` extension, in the same database as the rest of the data. Deleting a patient deletes their memories in the same transaction, and one backup covers everything.

**Success criteria**
- No code, config, env var, script, test, doc or generated file outside the dated history under `docs/superpowers/` names the old vector database (a static test enforces this; see Design 4).
- The knowledge base and patient memory work as before from the user's side: same search results shape, same scoring, same fallbacks on embedding failure.
- Patient memory is durable across FastAPI restarts when a database pool exists.
- Deleting a user through Django (admin or ORM) deletes their memory rows.
- Searching a patient's memory never returns another patient's rows.
- `make contract`, the Django and FastAPI suites, and CI stay green; CI and local Postgres run with the extension.

## Decisions (from the owner)

- **Drop the old vector database entirely**, both the knowledge base and patient memory, and put everything in pgvector.
- **No data migration.** The existing collections are abandoned; the knowledge base is re-embedded from its markdown and patient memory starts empty.
- **Nothing in the repo keeps the old name**, including renamed settings, scripts, log messages and docs.

## Assumptions (my calls; confirm in review)

- **Tables live in the existing Django `psychology` app** (it already owns the psychology tables and their patient foreign keys), not in a new app. This corrects the "new `memory` app" I mentioned while discussing the design.
- **No vector index.** Exact scan; at demo size it is fast. HNSW is a later change if data grows.
- **Typed columns** for what the old payloads held, not a JSON blob.
- **Re-indexing prunes** chunks that are no longer in the source (the old code only upserted).
- **Without a database pool** (unit tests, a machine with no Postgres) patient memory falls back to the existing in-process store. The hybrid wrapper goes away.
- **Dev and CI Postgres images** switch to `pgvector/pgvector:pg16`.

## Current state (2026-10-17)

- Two collections in an external service configured by `qdrant_url` and `qdrant_api_key` (`fastapi_ai/core/config.py`); it is not in either compose file. `cbt_knowledge` holds the CBT/psychoeducation knowledge base; `patient_memory` holds per-patient memories. Vector size 1536 (`sanadi-embedding` alias), cosine distance.
- Code (about 23 files mention it): `psychology/knowledge_ingestion.py` (`QdrantKnowledgeBase`: `reindex_sources`, `search`, `_rerank_hits`, `health_status`), `psychology/patient_memory.py` (`QdrantPatientMemoryStore`, `HybridMemoryStore`, `build_memory_store`), `psychology/memory_consolidation.py`, `psychology/router.py`, `main.py` (startup warm-up and the `qdrant_cbt` health flag, which is in the generated FastAPI OpenAPI schema and `frontend/lib/api/fastapi.d.ts`), `scripts/embed_psychology_qdrant.py`, `scripts/clear_patient_memory_qdrant.py`, settings in `core/config.py`, env examples, `backend/Psychology Architecture.md`, `backend/ARCHITECTURE.md`, tests (`test_embeddings_gateway.py`, `test_kb_mental_topics.py`, `test_llm_gateway.py`).
- Knowledge-base payload fields: source, category, url, language, content_kind, chunk_id, sanadi_topic, section_index, section_title, instrument, content_type, source_version, ingested_at, text. Filters: language (or English), source_version, minimum ingested_at.
- Memory payload fields: patient_id, text (truncated to 8000), created_at, session_id, session_number, session_ended_at, memory_type, emotion_at_time, distress_score, clinical_flag, superseded_by_session_id.
- Scoring is plain Python on top of the hits (`_rerank_hits`; `memory_scoring.py`: `cosine_hit_score`, `fuse_memory_scores`).
- The Django `psychology` app owns `PsychologyProfile`, `PsychologySession`, `TherapySession`, etc., with patient foreign keys that cascade.
- Dev Postgres is `postgres:16-alpine` (`docker-compose.yml`); CI jobs use the same image (`.github/workflows/ci.yml`). Supabase already offers the extension.

## Scope

**In:**
1. Django models and migration (extension plus two tables) in the `psychology` app; `pgvector` dependency in Django.
2. FastAPI Postgres-backed knowledge base and patient memory stores with the same public methods; removal of the old client dependency and every old name.
3. Renamed scripts, settings, health flag; regenerated OpenAPI schema and types.
4. Image changes for dev compose and CI; env examples; docs.
5. Tests, including real-database contract tests and the static no-old-name test.

**Out:**
- Any change to psychology behavior (project C stays paused).
- HNSW or any index; hybrid keyword search in SQL.
- Migrating existing data.
- New endpoints.

## Design

### 1. Data

Django migration enables the extension and creates two tables in the `psychology` app. Vectors are 1536-dimension `vector` columns.

`KnowledgeChunk`: `chunk_key` (unique text; replaces the old stable point ids so re-indexing is idempotent), `text`, `embedding`, `source`, `category`, `url`, `language`, `content_kind`, `chunk_id`, `sanadi_topic`, `section_index`, `section_title`, `instrument`, `content_type`, `source_version`, `ingested_at`. Indexes on `source_version` and `content_kind` are optional; the table holds hundreds of rows.

`PatientMemory`: `patient` foreign key to the user with Django `CASCADE`, `text` (8000), `embedding`, `created_at` (timestamptz), `session_id`, `session_number`, `session_ended_at`, `memory_type`, `emotion_at_time`, `distress_score`, `clinical_flag` (bool), `superseded_by_session_id`. Index on `(patient_id, created_at)`.

The cascade is Django-level: deleting a user through Django removes the rows; a raw SQL `DELETE` of a user is blocked by the foreign key.

Similarity is cosine: `1 - (embedding <=> query)`, matching the old score.

The embedding dimension is one shared setting (`embedding_dimensions`, renamed from the old vector-size setting); a test asserts the migration's column dimension equals it.

### 2. FastAPI stores

- `KnowledgeBase` (renamed from the old class) keeps its public methods (`reindex_sources`, `search`, `health_status`, `ensure_*` where still meaningful) and its rerank code unchanged. Search is one SQL query: filter by language (or English), `source_version`, minimum `ingested_at`; order by cosine distance; limit to the recall size. Rows are mapped to small hit objects exposing `.payload` and `.score`, so `_rerank_hits` and `cosine_hit_score` need no change.
- Re-indexing runs in one transaction: embed all chunks through `llm.embed` first (a gateway failure aborts the rebuild before touching the table), upsert by `chunk_key`, delete rows whose key is not in the new set.
- `PgPatientMemoryStore` implements `MemoryStore` (`append`, `top`, `search_by_message`). Append inserts a row; `top` selects the patient's newest rows; `search_by_message` runs a patient-filtered distance query, then the existing decay and clinical-boost scoring and dedupe, with the same fallback to `top`. `build_memory_store()` returns the Postgres store when a pool exists, otherwise the in-process store.
- Embeddings are sent as `'[…]'::vector` text parameters; FastAPI needs no new dependency. All queries are literal SQL on the single `core/db.py` pool, checked by the SQL contract test. The store methods are synchronous, so they are called from plain `def` code or behind `asyncio.to_thread`, as the event-loop test requires.
- Failure behavior is unchanged: a store error is logged (exception type, not patient text) and returns an empty result rather than failing the therapy turn.
- The hash-vector fallback for query embedding when the gateway is down stays as it is.

### 3. Scripts, settings, health

- `scripts/embed_psychology_qdrant.py` becomes `scripts/embed_psychology_kb.py`; `scripts/clear_patient_memory_qdrant.py` becomes `scripts/clear_patient_memory.py` (one patient id, or all).
- Remove every `qdrant_*` setting; rename the vector-size setting to `embedding_dimensions`; keep the other `psychology_kb_*` and `psychology_memory_*` settings as they are, with comments reworded.
- `main.py` startup warm-up no longer ensures collections or indexes; the health flag `qdrant_cbt` is renamed (`kb_ready`) and the OpenAPI schema and generated types regenerate with `make api-schema`.
- `qdrant-client` is removed from `sanadi-fastapi` with `uv remove`; `pgvector` is added to `sanadi-django` with `uv add`; the lock is committed.

### 4. No trace of the old name

All of the above renames come with a static test (in the FastAPI test suite) that scans the tracked files and fails if the word (any case) appears anywhere, with these exemptions only: dated history under `docs/superpowers/`, and the test file itself and this spec's own name for it. That includes the generated schema and types, `uv.lock`, env examples, scripts, docs (`backend/Psychology Architecture.md`, `ARCHITECTURE.md`, `AGENTS.md`, READMEs) and compose and CI files.

### 5. Images, deploy and CI

- `docker-compose.yml` `db` and the two Postgres services in `.github/workflows/ci.yml` use `pgvector/pgvector:pg16`.
- The dev data volume was created by `postgres:16-alpine`; reusing it under the Debian-based image can raise collation problems. Docs tell the owner to dump and restore, or recreate the dev database if its data is disposable. Agents never touch the dev database.
- The demo needs no new service. The migration creates the extension under the migrate role (Supabase's `postgres` role may do so). If extension creation is not permitted, the migration fails loudly; the fix is enabling the extension in the Supabase dashboard.
- The old `QDRANT_*` variables are removed from both env example files; leftovers in live env files are ignored.
- Docs: `AGENTS.md` architecture rule (vectors live in Postgres, tables owned by Django, accessed through `core/db.py`; dimension is one setting), the model-weights/embedding notes, and the READMEs.

## Error handling and testing

- **Real-database contract tests** (`backend/contract_tests`, throwaway `sanadi_contract` database with the real extension): insert/search round trip for both stores; patient isolation; Django user deletion cascades to memory rows; re-index idempotence and pruning; a failing embed aborts re-indexing and leaves the table unchanged.
- The SQL schema contract test covers every literal query automatically.
- **FastAPI unit tests** with fake rows for scoring/rerank wiring; existing tests that mention the old name are updated.
- **Static tests:** no-old-name sweep; embedding dimension equals the migrated column dimension; the event-loop test stays green.
- `make api-schema` drift check stays green.
- **Manual checklist (owner, before merge):**
  1. Recreate or restore the dev database on the new image; `make db-up`.
  2. Run `embed_psychology_kb.py`; the chunk count matches the markdown.
  3. Run a therapy session; the next session recalls it.
  4. Restart FastAPI; memory is still there.
  5. Delete a test patient in the Django admin; their memory rows are gone.

## Risks

- **Dev volume collation** (Design 5). Mitigation: documented dump/restore; recreate if disposable.
- **Extension permission** on the demo database. Mitigation: loud migration failure, dashboard fallback.
- **Exact scan cost** grows with data; fine for the demo, with HNSW as the recorded follow-up.
- **Embedding size is now in the schema**; changing the embedding model's dimension needs a migration and a re-embed.
- **Psychology behavior drift** if the hit mapping differs subtly from the old one. Mitigation: the rerank and memory-scoring code is unchanged, and the contract tests compare ordering on fixed vectors.
- **Static sweep false positives** (the word inside a binary or a lock hash). Mitigation: scan text files only.

## Open items for the plan

- Exact names for the renamed store classes and health flag.
- The `KnowledgeChunk` unique-key scheme (reuse the old stable-id inputs).
- Whether `ensure_payload_indexes`-style warm-up methods are removed or replaced by a single readiness check.
- Where the static sweep's exemption list lives.
