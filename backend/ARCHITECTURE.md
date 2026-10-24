# Sanadi Backend — Architecture

System-level overview of the hybrid backend. For the deep dive on any one subsystem, jump to the linked doc — this page only covers what's shared across all of them: the Django/FastAPI split, identity, and the one database both sides write to.

**Related:** [../README.md](../README.md) · [README.md](README.md)

---

## 1. System overview

Two Python services share one PostgreSQL database:

```mermaid
flowchart LR
  Browser[Next.js frontend]
  Django[Django — django_app :8000]
  FastAPI[FastAPI — fastapi_ai :8001]
  DB[(PostgreSQL)]

  Browser -->|REST, JWT cookie| Django
  Browser -->|REST| FastAPI
  Django -->|AI_SERVICE_URL| FastAPI
  Django --> DB
  FastAPI --> DB
```

- **`django_app`** — identity, RBAC, relational data, document/OCR orchestration, admin. The system of record for user-owned data (profiles, links, documents, plans).
- **`fastapi_ai`** — AI and ML inference: OCR extraction, screening models, monitoring tier derivation, psychology chat, nutrition/wellness generation, and the wording of care-coordination messages.
- **PostgreSQL** — one physical database (the `db` service in `docker-compose.yml` for local development). Django owns migrations for every table; FastAPI connects with its own lazy `psycopg_pool` (`fastapi_ai/core/db.py`) and both reads and writes some of those same tables directly (see [§6](#6-monitoring-risk-fusion--alerts) and [§7](#7-shared-database-contract-tests)) — there is no ORM or schema boundary between the two services beyond convention.
- Django reaches FastAPI over HTTP via `AI_SERVICE_URL` (defaults to `http://127.0.0.1:8001` locally, `http://fastapi_ai:8001` in Docker Compose). FastAPI never calls back into Django.

---

## 2. Identity, auth & RBAC

Auth is entirely Django's: `rest_framework_simplejwt`, with a custom cookie-based authenticator (`core.auth_authenticator.JWTCookieAuthentication`) instead of the default header-based one — the access token lives in an `httpOnly` cookie (`AUTH_COOKIE=access_token`), not `localStorage`.

| Setting | Value |
|---|---|
| Algorithm | Ed25519 (`EdDSA`), with the signing key's id in the `kid` header. Only Django holds the private key (`JWT_PRIVATE_KEY`, `JWT_KEY_ID`) |
| Access token lifetime | 30 minutes |
| Refresh token lifetime | 7 days, rotated + blacklisted after use (`ROTATE_REFRESH_TOKENS`, `BLACKLIST_AFTER_ROTATION`) |
| Default DRF permission | `IsAuthenticated` on every view unless explicitly overridden |

**FastAPI only verifies tokens, it cannot mint them.** `fastapi_ai/core/security.py` decodes the access token (header or `access_token` cookie), picks the public key by the `kid` header from `JWT_PUBLIC_KEYS` (a JSON object, kid to base64 PEM) and accepts only `EdDSA`; empty or malformed `JWT_PUBLIC_KEYS` rejects every token (401). The private key sits in `backend/jwt-private.env`, which only the Django-image containers (`django_app`, `worker`, `beat`, and the demo `migrate` service) receive. For the document-extraction call Django mints a 5-minute token with `role: "service"` (`documents/services/pipeline.py`, checked by `extraction/router.py`). Rotation: publish the new public key, then switch the signing key, then drop the old public key after 7 days (the refresh lifetime). `core/rbac.py` checks the role; `core/patient_access.py` checks the patient link (and, for doctors, `DoctorProfile.is_verified`). Service-to-service routes carry no user token and are gated by `X-Internal-Key` (`core/internal_auth.py`).

**RBAC** is a single `role` field on `User` (`users/models.py`): `UserRole.PATIENT | DOCTOR | CAREGIVER`. Relationships, not a permissions matrix, carry most of the access logic — `PatientDoctorLink` and `PatientCaregiverLink` (with an `accepted`/pending status) gate who can see a given patient's data, checked per-view rather than through a shared ability/policy layer.

**Doctor verification.** A doctor account is created unverified. An admin sets `DoctorProfile.is_verified` in the Django admin. Until then the doctor is not listed to patients, cannot be linked, and every patient-scoped read returns nothing.

**Cookies.** Auth cookies are `httpOnly`, `Secure`, `SameSite=Lax`. The frontend must reach the API through same-origin rewrites; a cross-site frontend origin is not supported.

**Files.** Medical documents are stored under `private_media/` and streamed only by the document views after an access check. `/media/` (profile pictures) requires a session.

---

## 3. Module map

| Django app (`django_app/`) | Owns |
|---|---|
| `users` | Accounts, roles, patient/doctor/caregiver profiles, care-team links |
| `documents` | Document upload, storage, OCR pipeline orchestration (calls FastAPI `extraction`) |
| `clinical` | Clinical records, synthetic dataset generation for model training |
| `monitoring` | `HealthAlert` / risk-tier persistence |
| `coordination` | Care coordination: detectors, rules, daily digest, message writes — see [coordination/README.md](django_app/coordination/README.md) |
| `screening` | Screening request/result persistence (models run in FastAPI) |
| `nutrition` | Meal/exercise plans, adherence tracking |
| `psychology` | Session/assessment persistence (chat + inference run in FastAPI) |
| `carecircle` | Caregiver/family updates and coordination |
| `core` | Settings, JWT/auth wiring, URL root |

| FastAPI service (`fastapi_ai/`) | Owns |
|---|---|
| `extraction` | OCR + structured extraction pipeline — see [OCR Architecture.md](OCR%20Architecture.md) |
| `screening` | Tongue and cataract inference models |
| `monitoring` | Risk tier from the ADA category plus image overrides → `RiskAssessment`/`HealthAlert` writes |
| `psychology` | Chat, emotion assessment, knowledge base and patient memory in pgvector — see [Psychology Architecture.md](Psychology%20Architecture.md) |
| `nutrition` / `wellness` | Vision-based food analysis, weekly plan generation — see [Weekly Wellness Plan Architecture.md](fastapi_ai/wellness/Weekly%20Wellness%20Plan%20Architecture.md) |
| `clinic` | Retinopathy and other clinic-facing inference |
| `agent` | Wording for care-coordination messages (`POST /agent/compose` only) — see [agent_architecture.md](fastapi_ai/agent/agent_architecture.md) |
| `core` | Settings, shared DB pool, CORS |

The names do not line up one to one. Who pairs with whom:

| Feature | Django app (data) | FastAPI module (models) |
|---|---|---|
| Medical documents, OCR | `documents` | `extraction` |
| Patient self-screening (tongue, cataract) | `screening` | `screening` |
| Doctor imaging (retinopathy, DFU, thermal foot) | `clinical` | `clinic` |
| Risk fusion, alerts | `monitoring` | `monitoring` |
| Care coordination | `coordination` | `agent` (compose only) |
| Meal photo analysis | (none; result is not stored) | `nutrition` |
| Weekly wellness plan | `nutrition` | `wellness` |
| Psychology companion | `psychology` (tables, vectors) | `psychology` |
| Appointments, care team | `carecircle`, `users` | (none) |

`screening` and `clinic` are both image models; the split is by role: `screening` is called by patients, `clinic` by doctors.

---

## 4. Documents & OCR pipeline

Django owns the workflow; FastAPI owns the models. A document upload is orchestrated by `documents/services/pipeline.py`, which calls the FastAPI `extraction` service over HTTP:

```
upload → preprocessing → azure_ocr → llm_extract → merge_validate → medication_verify → persisted result
```

- `extraction/services/azure_ocr.py` is the only OCR engine (Azure Document Intelligence `prebuilt-layout`); PDFs go to Azure as-is. If Azure is unconfigured or the call fails it raises `AIUnavailable`, which surfaces as HTTP 503 rather than an empty result.
- `llm_extract.py` turns raw OCR text into structured fields via an LLM call.
- `merge_validate.py` reconciles OCR + LLM output; `medication_verify.py` cross-checks extracted medications.
- Django's `documents/services/pipeline.py` persists the result, and `users/access.py` handles per-role read access. Medication verification runs only in FastAPI (`extraction/services/medication_verify.py`).

Full pipeline detail, prompts, and evaluation harness: [OCR Architecture.md](OCR%20Architecture.md).

---

## 5. Screening models

`fastapi_ai/screening/` runs two independent, non-invasive screening models, each behind its own service module: `tongue_pt_service.py` and `cataract_pt_service.py` (PyTorch vision models). Django's `screening` app only persists requests/results — inference always happens in FastAPI. Results feed into the monitoring tier derivation (§6), where severe findings can raise the tier.

---

## 6. Monitoring: risk fusion & alerts

Django decides the ADA glycemic category (`django_app/monitoring/glycemic.py`, ADA 2026 bands, 365-day window, lab-sourced confirmation) from the profile and lab tests, and stores it in `monitoring_glycemicstatus`. `fastapi_ai/monitoring/services/fusion_service.py` reads that row plus the latest screening scores, and `monitoring/services/tier.py` maps the category to an urgency tier (low / high / critical) with rules: a severe DR, cataract or foot-ulcer finding can raise it, and nothing lowers it. No model is involved: the LightGBM tabular diabetes model and the late-fusion predictor are retired, and the UI never shows a percentage of diabetes.

`monitoring/services/persistence.py` then writes `RiskAssessment` and `HealthAlert` rows **directly into Postgres from FastAPI**, via the shared `psycopg` pool — not through Django's ORM or REST API. This is the one deliberate exception to "Django owns writes": it's fast and simple today, but a Django migration touching these tables could break FastAPI's raw SQL, so `backend/contract_tests/` plans every literal SQL statement in FastAPI against the migrated schema in CI (`make contract` locally).

A new crisis or risk assessment publishes the Celery task `coordination.evaluate`, and a daily beat task runs a digest. The Django `coordination` app detects signals, applies fixed rules and writes the `HealthAlert`, `FamilyUpdate` and `CrisisEscalation` rows itself. It asks FastAPI (`fastapi_ai/agent/`) only to word the messages. Flow, signals and the send-once rule: [coordination/README.md](django_app/coordination/README.md). Compose contract: [agent_architecture.md](fastapi_ai/agent/agent_architecture.md).

---

## 7. Shared-database contract tests

Both services touch the same tables, so `backend/contract_tests/` checks the seams that unit tests inside one service cannot see:

- **`test_sql_schema_contract.py`** parses every literal SQL statement in `fastapi_ai` and plans it (`EXPLAIN`-style, nothing is executed) against the schema Django migrated. A renamed or dropped column that FastAPI still uses fails here instead of in production. Non-literal SQL that cannot be scanned must be listed with a reason in `DYNAMIC_SQL`.
- **`test_patient_access_parity.py`** seeds one actor/patient matrix (patients, verified/unverified doctors, accepted/pending/unlinked caregivers) and asserts that Django's `users.access.can_access_patient_documents` and FastAPI's `core.patient_access.assert_patient_access` give the same answer, and that the answer equals the expected allow/deny written in the matrix. To extend it when a role, link table or link status is added, follow the steps in that file's docstring: seed the new actors, add a `(actor, target, label, expected)` row for each allowed and denied situation, and change both services together.
- **`test_consent_version.py`** asserts Django's `consent.policy.CURRENT_VERSION` equals the version FastAPI's `core/consent.py` expects. Bump both together.
- **`test_guard.py`** pins the safety guard: the suite refuses to start unless `DATABASE_URL` names a database ending in `_contract`. There is no CI exception; the CI `contract` job uses a service container database with that name too. The parity test commits real rows (FastAPI uses its own connections), so it must never run against a development database.

Run it from the repository root (Docker Desktop must be running so the `sanadi-db` container is up; start it with `make db-up`):

```bash
make contract
```

This creates the throwaway database `sanadi_contract` if missing, runs `manage.py migrate` against it only, then runs `pytest contract_tests`. The development database is never migrated or read.

---

## 8. Runtime notes

**Environment precedence.** An exported environment variable beats the same key in `backend/.env` in both services (`.env` is loaded without `override`). If a shell still has an old `DATABASE_URL` or key exported, it wins; unset it.

**CPU-only image.** torch is locked from the PyTorch CPU index for Linux in `backend/uv.lock`, the Dockerfile and CI install from that lock with `uv sync --frozen`, and a static test (`tests/test_cpu_torch_lock.py`) guards the lock and the Dockerfile against drifting to CUDA. The built image reports `torch.version.cuda` = None and torch 2.14.1+cpu (verified during phase 1). GPU inference would need a deliberate change to the Dockerfile.

**Performance rules** (FastAPI):

1. No blocking calls in `async def` routes. Torch inference, sync `psycopg`, `requests` and OpenCV belong in plain `def` routes (FastAPI runs them in its threadpool) or behind `asyncio.to_thread`. `tests/test_event_loop.py` scans the routers and fails on offenders.
2. One database pool: `core.db.get_connection_pool()`, sized by `db_pool_max_size` (default 16; budgeting 16 more for Django, the total stays far below Postgres' default `max_connections` of 100). Do not create another pool.
3. Do not add uvicorn `--workers`: every worker process loads its own copy of every model into memory.
4. Inference runs under a per-service lock where Grad-CAM hooks exist (`_inference_lock`), because the hooks keep state on the shared model.
5. The CI jobs `contract` and the frontend test and build steps are new; keep them green.

---

## Background jobs

Slow work runs outside the request cycle in a Celery worker. It uses the Django image, so it shares settings and the database with `django_app`; Redis is the broker (`REDIS_URL`) and there is no result backend, because job state lives in the database rows.

- Services: `redis` (not persistent, so a Redis restart drops queued jobs; their `pending` rows are swept to `failed` after 15 minutes by `jobs.fail_stuck` and the user retries), `worker` (`--concurrency=4`), and `beat` (one instance only; it holds the schedule in `CELERY_BEAT_SCHEDULE`).
- Settings in `core/settings.py` under the `CELERY_` namespace: `acks_late` with prefetch 1, a 840 s soft and 900 s hard time limit, and a 1800 s `visibility_timeout`, which must stay above the hard limit or Redis redelivers a task that is still running. A crash redelivers the task, so tasks must be idempotent.
- Views enqueue with `core.ai_tasks.enqueue_after_commit` (on commit; a broker error is logged, never raised into the request). Under `manage.py test`, tasks run eagerly.
- Gunicorn runs `--worker-class gthread`, where `--timeout` (30 s) is a worker heartbeat limit, not a per-request kill. Requests are expected to be short because slow AI calls run in the worker.

---

## Vectors in Postgres

The psychology knowledge base and per-patient memory are `vector(1536)` columns in Django-owned tables `psychology_knowledgechunk` and `psychology_patientmemory` (the `vector` extension is created by a Django migration). FastAPI reads and writes them through the shared `core/db.py` pool with literal SQL, so the schema contract test covers every query. Search is an exact cosine scan (`1 - (embedding <=> query)`), with no vector index. `embedding_dimensions` is the single dimension setting; changing it needs a migration and a re-embed. Memory rows belong to the patient (`ForeignKey` with `CASCADE`), so deleting a user through Django removes them. Re-index the knowledge base with `backend/fastapi_ai/scripts/embed_psychology_kb.py` (it always replaces the table content, after the embeddings succeed). The dev and CI databases run `pgvector/pgvector:pg16`.

## API contracts

The frontend's API types are generated, not hand-written. `make api-schema` writes `frontend/lib/api/schema/django.json` (drf-spectacular) and `fastapi.json` (`backend/fastapi_ai/scripts/dump_openapi.py`), then `pnpm gen:api-types` turns them into `django.d.ts` and `fastapi.d.ts`. All four files are committed, and the CI `api-schema` job fails on any diff.

- Django exposes only the operations listed in `core/api_schema.py` `ALLOWED_OPERATIONS` (method plus `{id}`-style path template). To add one, add the entry and a documenting serializer with `@extend_schema`; views are not rewired through it.
- Each documented operation has a conformance test that calls the real view and checks its output keys against the declared serializer, so a new, renamed or missing key fails the test.
- `frontend/lib/api/client.ts` wraps `openapi-fetch` for both schemas. A non-OK response rejects with an `Error` whose message is the raw response body.

---

## 9. Known simplifications

| Simplification | Why it's fine today | What a hardening pass would touch |
|---|---|---|
| FastAPI writes some tables directly via raw `psycopg` (monitoring) instead of going through Django | Fast to build, single shared DB, small team | Route these writes through a Django-owned internal API (the schema contract is already checked by `backend/contract_tests/`) |
| RBAC is a single `role` field plus per-view relationship checks, no shared policy/ability layer | Three roles, checks are still simple enough to read at a glance | A CASL-style shared ability definition once role/permission combinations grow past a handful of views |
| Patient-data access is audited (`audit.AuditEvent`), but other clinical state changes are not: they are point-in-time DB rows with no event log | Access was the compliance-relevant gap; no requirement yet for the rest | An append-only audit trail for clinical actions (document verdicts, risk-tier changes) if this needs to satisfy real health-data audit requirements |

---

## 10. Related documents

- [OCR Architecture.md](OCR%20Architecture.md) — full extraction pipeline, prompts, evaluation
- [Psychology Architecture.md](Psychology%20Architecture.md) — chat, emotion models, pgvector knowledge base and memory
- [fastapi_ai/wellness/Weekly Wellness Plan Architecture.md](fastapi_ai/wellness/Weekly%20Wellness%20Plan%20Architecture.md) — nutrition/wellness generation
- [fastapi_ai/agent/agent_architecture.md](fastapi_ai/agent/agent_architecture.md) — care-coordination compose endpoint
- [docs/superpowers/specs/2026-10-24-ada-glycemic-category-design.md](../docs/superpowers/specs/2026-10-24-ada-glycemic-category-design.md) — ADA glycemic category and tier derivation
- [README.md](README.md) — Docker/local run instructions
