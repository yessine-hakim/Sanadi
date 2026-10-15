# pgvector, asymmetric JWT and patient-data audit log (phase 5): brainstorm notes

Date: 2026-10-15 · Status: **brainstorm not started with the owner; notes only, not an approved spec**
Phase **5** of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md). Three independent items that may become three small specs. Azure Blob media storage (roadmap item 7) was skipped by the owner and is not part of this phase.

Context: Sanadi is a demo and portfolio project with a Supabase database (Postgres with the `vector` extension available), deployed to one VM. These items matter for the product's trust story with health data, not for scale.

## 5a. Replace Qdrant with pgvector

**Goal:** one fewer external service. Patient memories live beside patient data, so deleting a patient deletes their vectors in the same transaction. One backup covers everything.

**Current state (2026-10-15):**
- Qdrant is an external service, configured by `qdrant_url` and `qdrant_api_key` in `fastapi_ai/core/config.py`. It is not in either compose file.
- Two collections: `cbt_knowledge` (the CBT and psychoeducation knowledge base) and `patient_memory` (per-patient episodic memory).
- Vector size 1536 (`text-embedding-3-small` through the `sanadi-embedding` alias).
- Code using it:
  - `psychology/patient_memory.py` (`QdrantPatientMemoryStore`: `upsert`, `search`/`query_points`)
  - `psychology/knowledge_ingestion.py` (KB ingestion, `upsert`)
  - `psychology/memory_consolidation.py`
  - `psychology/router.py`
  - `main.py` (startup wiring, health flag `qdrant_cbt`)
  - `scripts/embed_psychology_qdrant.py`, `scripts/clear_patient_memory_qdrant.py`

**Options:**
- Django owns the tables through a migration enabling `CREATE EXTENSION vector` (pgvector's `vector(1536)` column via `pgvector`'s Django field or raw SQL). FastAPI reads and writes through `core/db.py`, and the SQL contract test covers it.
- Or FastAPI owns the vector tables outside Django's migrations, which breaks the "Django owns the schema" rule. Not recommended.
- Index choice: HNSW (better recall, more memory) versus IVFFlat; at demo data sizes even an exact scan is fast.

**Open questions:**
1. Keep the CBT knowledge base in Postgres too, or only patient memory? (Recommended: both, to drop Qdrant entirely.)
2. Data migration from the existing Qdrant collections, or re-embed from source (the KB markdown under `psychology data`) and start patient memory empty?
3. The local dev database (`postgres:16-alpine` in `docker-compose.yml`) needs the extension: switch to the `pgvector/pgvector:pg16` image.
4. Does this land before or after project C (psychology), which reshapes how memory is used?

## 5b. Asymmetric JWT

**Goal:** FastAPI can only verify tokens, never mint them. Today a compromised FastAPI could forge any user's token.

**Current state (2026-10-15):**
- Django `SIMPLE_JWT`: `SIGNING_KEY = JWT_SHARED_SECRET` (falling back to `SECRET_KEY`), `ALGORITHM = "HS256"`.
- FastAPI verifies with `jwt_shared_secret` and `jwt_algorithm = "HS256"` (`core/config.py`, `core/security.py`, PyJWT since phase 1).
- Django also mints a short-lived service token for FastAPI in `documents/services/pipeline.py:_get_service_token` with a hard-coded `"role": "patient"` ("elevation for processing"). This should become a dedicated service identity, not a patient role.
- Cross-service compatibility is proven by `backend/contract_tests/test_jwt_compat.py`.

**Options:** RS256 or EdDSA (Ed25519, smaller keys, supported by PyJWT and simplejwt with `cryptography`). The private key lives only in Django's env, and the public key in FastAPI's env (or a JWKS endpoint Django serves).

**Open questions:**
1. Algorithm: EdDSA (recommended) or RS256.
2. Key distribution: env vars (simple) or a Django JWKS endpoint that FastAPI fetches and caches (supports rotation).
3. The service token: a distinct `"role": "service"` claim with FastAPI routes allowing it only where needed, or replace it with the existing `X-Internal-Key` for service-to-service calls.
4. Rotation story for the demo: none, or a `kid` header from day one.

## 5c. Audit log of patient-data access

**Goal:** a record of who viewed or changed which patient's data, and when. Expected for a health app, and a strong trust signal in a demo.

**Current state (2026-10-15):** no audit log. `backend/ARCHITECTURE.md` lists it as a known gap ("no event/audit log ... state changes are point-in-time DB rows").

**Options:**
- An append-only `AuditEvent` table in Django: actor, patient, action, resource type and id, timestamp, request id once phase 2 adds request ids.
- Written from the single access chokepoint: `users/access.py` (`can_access_patient_documents` and `resolve_patient_scope`) on the Django side, and `core/patient_access.py` on the FastAPI side (FastAPI writes through `core/db.py`, covered by the SQL contract test).
- Or middleware that logs every request touching a patient id, which is noisier and less precise.
- A read-only view for the patient ("who looked at my data") and for admins.

**Open questions:**
1. What counts as an event: reads too, or only writes and document downloads?
2. Who can see the log: the patient themself, their doctors, admins only?
3. Retention for the demo (keep everything, or cap).
4. Depends on phase 2 for request ids; ship without them first, or wait?

## Order within the phase

Recommended: 5c (audit log; biggest product signal, smallest risk), then 5b (JWT), then 5a (pgvector, which interacts with project C).
