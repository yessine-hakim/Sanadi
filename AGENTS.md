# AGENTS.md

Instructions for AI coding agents working in this repository. Read this first. Human-facing setup is in [README.md](README.md).

## What Sanadi is

A health platform for adults with diabetes, with patient, doctor and caregiver roles.
- **Next.js 16** frontend (`frontend/`, pnpm).
- **Django** (`backend/django_app/`): identity, RBAC and relational data.
- **FastAPI** (`backend/fastapi_ai/`): every AI, LLM and OCR path.
- A **LiteLLM** proxy in front of all LLM providers.
- Django and FastAPI share one **PostgreSQL** database.
- Design notes: [backend/ARCHITECTURE.md](backend/ARCHITECTURE.md).

## Where things are going

- Roadmap and phase order: [docs/superpowers/specs/2026-10-14-platform-upgrade-roadmap.md](docs/superpowers/specs/2026-10-14-platform-upgrade-roadmap.md). Phase 1 (lockfiles and CD) is implemented. Where each remaining phase stands:
  - Phase 2, observability: paused at brainstorm; [notes](docs/superpowers/specs/2026-10-15-observability-brainstorm.md).
  - Phase 3, background jobs (Redis + Celery): implemented; [spec](docs/superpowers/specs/2026-10-15-background-jobs-design.md), [plan](docs/superpowers/plans/2026-10-15-background-jobs.md).
  - Phase 4, typed API client + TanStack Query: 4a done, 4b implemented; [notes](docs/superpowers/specs/2026-10-15-typed-api-client-brainstorm.md). Split in two:
    - 4a, typed API contracts (OpenAPI schemas, generated types, typed client): done; [spec](docs/superpowers/specs/2026-10-15-typed-api-contracts-design.md), [plan](docs/superpowers/plans/2026-10-15-typed-api-contracts.md).
    - 4b, TanStack Query data layer: implemented in `frontend/lib/queries/` for the wellness planner and medical documents screens; [spec](docs/superpowers/specs/2026-10-15-query-data-layer-design.md), [plan](docs/superpowers/plans/2026-10-15-query-data-layer.md).
  - Phase 5, audit log, asymmetric JWT, pgvector: [notes](docs/superpowers/specs/2026-10-15-data-and-security-hardening-brainstorm.md). Split in three:
    - 5a, pgvector: implemented; [spec](docs/superpowers/specs/2026-10-17-pgvector-design.md), [plan](docs/superpowers/plans/2026-10-17-pgvector.md).
    - 5b, asymmetric JWT: implemented; [spec](docs/superpowers/specs/2026-10-16-asymmetric-jwt-design.md), [plan](docs/superpowers/plans/2026-10-16-asymmetric-jwt.md).
    - 5c, audit log of patient-data access: implemented; [spec](docs/superpowers/specs/2026-10-16-audit-log-design.md), [plan](docs/superpowers/plans/2026-10-16-audit-log.md).
- Care-coordination redesign: implemented. Django `coordination` app decides with rules and sends; FastAPI only composes wording; [spec](docs/superpowers/specs/2026-10-21-care-coordination-redesign-design.md), [plan](docs/superpowers/plans/2026-10-21-care-coordination-redesign.md).
- Gap fixes: A crisis loop closure, B notifications, C consent and disclaimer, D account basics (E glucose log is covered by D1 below). C: implemented; [spec](docs/superpowers/specs/2026-10-24-consent-and-disclaimer-design.md), [plan](docs/superpowers/plans/2026-10-24-consent-and-disclaimer.md). A: implemented; [spec](docs/superpowers/specs/2026-10-22-crisis-loop-closure-design.md), [plan](docs/superpowers/plans/2026-10-22-crisis-loop-closure.md).
- Care circle gaps (doctor visit outcomes, caregiver invite by username or email and leaving a circle, two-way family updates): implemented on branch `care-circle-gaps`; [spec](docs/superpowers/specs/2026-10-29-care-circle-gaps-design.md), [plan](docs/superpowers/plans/2026-10-29-care-circle-gaps.md).
- ADA glycemic category: implemented on branch `ada-glycemic-category`; [spec](docs/superpowers/specs/2026-10-24-ada-glycemic-category-design.md), [plan](docs/superpowers/plans/2026-10-24-ada-glycemic-category.md).
- Diabetes depth roadmap ([roadmap](docs/superpowers/specs/2026-10-23-diabetes-depth-design.md)), three sub-projects in order:
  - D1, glucose log and lab trends: implemented on branch `diabetes-d1-glucose-labs`; [spec](docs/superpowers/specs/2026-10-23-glucose-log-and-lab-trends-design.md), [plan](docs/superpowers/plans/2026-10-23-glucose-log-and-lab-trends.md).
  - D2, glycemic index and load: not started.
  - D3, lab ML: not started.
- Multilingual crisis detection (keywords in en, fr, ar, Derja and Arabizi plus a sanadi-small check; safe reply in the patient's language): implemented on branch `feat/crisis-multilingual`; [spec](docs/superpowers/specs/2026-11-05-multilingual-crisis-detection-design.md), [plan](docs/superpowers/plans/2026-11-05-multilingual-crisis-detection.md).
- Email notifications (gap fix B, first step: coordination messages, title only, outbox + Celery sender, unsubscribe, per-user language): implemented on branch `feat/email-notifications`; [spec](docs/superpowers/specs/2026-11-05-email-notifications-design.md), [plan](docs/superpowers/plans/2026-11-05-email-notifications.md).
- Account basics (gap fix D: verified email, password reset, change password and email, other sessions signed out on a password change): implemented on branch `feat/account-basics`; [spec](docs/superpowers/specs/2026-11-11-account-basics-design.md), [plan](docs/superpowers/plans/2026-11-11-account-basics.md).
- Care circle emails (rest of gap fix B: visit booked, visit cancelled, family update; title only, event-keyed outbox rows): implemented on branch `feat/care-circle-emails`; [spec](docs/superpowers/specs/2026-11-11-care-circle-emails-design.md), [plan](docs/superpowers/plans/2026-11-11-care-circle-emails.md).
- **Psychology module (project C), paused.** Resume from the open questions in [docs/superpowers/specs/2026-10-14-psychology-affect-brainstorm.md](docs/superpowers/specs/2026-10-14-psychology-affect-brainstorm.md). It is not an approved spec.
- Past specs and plans are in `docs/superpowers/`. They are history: add new files there, do not rewrite old ones.

## Architecture rules

- **All AI and LLM code lives in FastAPI.** Django calls FastAPI over HTTP with `X-Internal-Key`. Django must never import model code.
- **Every LLM call goes through `core/llm.py`** (FastAPI), which talks to the LiteLLM proxy by alias: `sanadi-small`, `sanadi-large`, `sanadi-embedding`, `sanadi-transcribe`, `sanadi-tts`. Usage metering and the per-user daily token cap live in the app, not in the proxy. Never call a provider SDK directly.
- **OCR is Azure Document Intelligence only.** It raises `AIUnavailable` (HTTP 503) when it is unconfigured or failing. Tesseract was removed on purpose.
- **Removed on purpose; do not re-add:**
  - The kids module. It will be rebuilt later with a new stack.
  - ElevenLabs TTS.
  - Any Hugging Face Inference API path.
- **Background jobs:** Celery in the Django image, with Redis as the broker (`REDIS_URL`) and no result backend. The compose services `redis`, `worker` and `beat` run it; the app is `backend/django_app/core/celery.py`. Tasks are `acks_late` (a crash redelivers them, so they must be idempotent), with a 900 s hard limit under a 1800 s visibility timeout. Django views enqueue only through `core.ai_tasks.enqueue_after_commit` (on-commit, broker errors logged, never a 500). FastAPI publishes only through `core/jobs.enqueue`; every task name it sends must be in `PUBLISHED_TASKS`, which the contract test checks against the worker's registry. Redis is not persistent; job state lives in database rows.
- **Consent:** append-only `consent.ConsentRecord`, versioned by `consent/policy.py` `CURRENT_VERSION`; a contract test checks it matches FastAPI's copy, so bump both. FastAPI checks it in `core/consent.py`: `assert_consent(claims, ...)` for user routes (including Django's `role:"service"` token) and `assert_patient_consent(patient_id)` for internal-key routes. Both fail closed and return 403 `consent_required`. `tests/test_consent_coverage.py` fails any POST or websocket AI route that calls neither; a new AI route must call one, or be added to `CONSENT_EXEMPT` (now only `/psychology/knowledge/reindex`). Django AI-triggering views use `HasAIConsent`.
- **Glycemic category:** decided by Django `monitoring/glycemic.py` from the profile and lab tests (ADA 2026 bands, 365-day window, lab-sourced confirmation). FastAPI only derives the urgency tier from the stored `monitoring_glycemicstatus` row plus the image overrides (`monitoring/services/tier.py`). The LightGBM tabular model is retired; do not re-add it. No percentage of diabetes anywhere in the UI.
- **Patient-access rule:** defined in `backend/django_app/users/access.py`, and mirrored in FastAPI `core/patient_access.py`. A parity test in `backend/contract_tests/` proves they agree. Change both together, and add matrix rows for any new relationship type.
- **Audit log:** access to a patient's data by anyone but the patient, and every denial, is recorded in `audit.AuditEvent` from the two chokepoints (`users/access.py`, `core/patient_access.py`). Doctor scope reads in the clinical views, the dashboard overview and the doctor appointments list are also recorded, one row per patient in scope (the appointments list: one per patient in the result). Not recorded: inline denials in `carecircle/views/` (a patient booking for another patient, a patient cancelling another patient's appointment, a doctor changing another doctor's visit, which returns 404), `DashboardMyPatientsView` (names only), and system actors (Celery, internal-key calls). A new endpoint that checks access outside the chokepoints is not logged. The log is append-only (app-level) and fail-open; patients read their own events at `/api/v1/audit/access`.
- **JWT:** only Django signs tokens: Ed25519 (`EdDSA`) with a `kid` header. FastAPI only verifies, with the public keys in `JWT_PUBLIC_KEYS` (JSON, kid to key; `backend/.env`, both backends). The private key (`JWT_PRIVATE_KEY`, `JWT_KEY_ID`) lives only in `backend/jwt-private.env` (demo: `backend/jwt-private.env.demo`), which only `django_app`, `worker`, `beat` (and the demo `migrate`) receive; never give it to `fastapi_ai`. Django-to-FastAPI extraction calls use a 5-minute `role: "service"` token. Rotation order: publish the new public key, then switch `JWT_KEY_ID` and `JWT_PRIVATE_KEY`, then drop the old public key after 7 days (refresh lifetime). Without a private key Django DEBUG uses a throwaway key and non-DEBUG refuses to start; FastAPI without public keys returns 401 for every token. `make jwt-keys` generates a pair.
- **FastAPI SQL:** every literal `execute()` is checked against the migrated schema by `backend/contract_tests/test_sql_schema_contract.py`. Dynamic SQL must be listed in its `DYNAMIC_SQL` allowlist, which is currently empty; keep it that way.
- **Django tests need pgvector:** the migrations create the `vector` extension, so `manage.py test` must run against a `pgvector/pgvector:pg16` Postgres. A dev container still on `postgres:16-alpine` fails; recreate it or point `DATABASE_URL` at a throwaway pgvector container (see [backend/README.md](backend/README.md#database-image-pgvector)).
- **Vectors live in Postgres:** the psychology knowledge base and patient memory are `vector(1536)` columns in tables owned by Django's `psychology` app (`KnowledgeChunk`, `PatientMemory`). FastAPI reads and writes them through `core/db.py` with literal SQL, with no vector index (exact scan). `embedding_dimensions` is the one dimension setting; changing it needs a migration and a re-embed (a contract test checks it matches the column). Re-index with `backend/fastapi_ai/scripts/embed_psychology_kb.py`. The dev database and both CI Postgres services run `pgvector/pgvector:pg16`; the old dev volume came from `postgres:16-alpine`, so dump and restore it or recreate it (see `backend/README.md`).
- **One DB pool in FastAPI:** `core/db.py` (`db_pool_max_size`, default 16). Do not create others.
- **Never block the event loop:** CPU-bound inference and synchronous DB or network calls go in plain `def` routes or behind `asyncio.to_thread`. A static test enforces this. Do not add uvicorn `--workers`, because each worker loads its own copy of the torch models; scale by replicas.
- **Production is CPU-only.** torch is locked from the PyTorch CPU index for Linux in `backend/uv.lock`; `test_cpu_torch_lock.py` guards it. Docker and CI install with `uv sync --frozen`.
- **Dependencies:** one uv workspace in `backend/` (members `sanadi-django`, `sanadi-fastapi`) with one lock, `backend/uv.lock`, and one venv, `backend/.venv`. Change them with `uv add`/`uv remove --package <name>` run in `backend/`, then commit the lock. CI fails if the lock is stale (`uv lock --check`).
- **Environment:** `load_dotenv` never uses `override=True` (a test enforces this). An exported variable beats `backend/.env`.
- **Frontend routing:**
  - Backend route prefixes live once, in `frontend/lib/backend-routes.json`.
  - The `config.matcher` in `frontend/proxy.ts` is a static literal, because Next truncates proxied bodies over 10 MB, so backend traffic must never enter `proxy()`. A Vitest test keeps the matcher in sync with the JSON list; update both.
  - Frontend overview: [frontend/README.md](frontend/README.md).
- **API contracts:** the frontend's types come from `frontend/lib/api/schema/*.json`, generated by `make api-schema`. the Django OpenAPI schema includes only the operations in `core/api_schema.py` `ALLOWED_OPERATIONS`; add an entry (plus a declared serializer) when a frontend module starts calling a new Django endpoint. CI fails if the committed schemas or types are stale.
- **Frontend data loading:** screens read and poll backend data through the hooks in `frontend/lib/queries/` (TanStack Query over the typed API modules). New screens use them; do not hand-roll fetch effects or polling loops. Query keys always include the patient or resource id. `pollWhile` is safe to call inline, but every observer of a query must use the same options (the poll clock is shared per query), and polling tests need `useFakeTimersAsClient()` from `frontend/lib/queries/test-env.ts`. Screens not yet migrated still use `useEffect` loaders.
- **Avatars** (`.glb`, about 66 MB) stay in git. Git LFS was deferred by the owner.
- **Model weights** go in gitignored `**/models/` folders. Never baked into images; dev and demo compose mount them (`./backend/fastapi_ai/<service>/models` in dev, `./models/<service>` in demo). Load weights from local files; never download at runtime.

## Safety rules

- **Never read secrets:** `backend/.env`, `backend/litellm.env`, `backend/jwt-private.env`, `backend/jwt-private.env.demo`, `litellm_config.yaml` (live configs). Only `*.example` files may be read.
- **Never migrate or test against the dev database.** Contract tests use the throwaway database `sanadi_contract` in the `sanadi-db` container, with an explicit `DATABASE_URL`. The guard refuses any database not named `*_contract`.
- **Do not paste raw pytest failure output** into reports. A failing settings object can print its repr with secrets in it; summarise instead.
- The LiteLLM proxy must not receive `DATABASE_URL`. That is why it has its own `backend/litellm.env`.

## Commands

Run these from the repository root unless noted. The dev machine is Windows; `make` needs a POSIX `sh` (Git Bash).

| What | Command |
|---|---|
| Postgres + LiteLLM + Redis (Docker) | `make db-up` |
| Django + FastAPI locally | `make backend-local` |
| Redis + Celery worker + beat (Docker) | `docker compose up -d --wait redis worker beat` |
| Celery worker locally (Windows needs the solo pool) | `cd backend/django_app && ../.venv/Scripts/python.exe -m celery -A core worker --pool=solo --loglevel=info`, with Redis up |
| Install dependencies | `cd backend && uv sync --all-packages --group dev` |
| Django tests | `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test` (needs Docker Desktop running) |
| FastAPI tests | `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q` |
| Contract tests | `make contract` |
| Regenerate API schemas and types | `make api-schema` |
| Generate a JWT key pair (prints, writes nothing) | `make jwt-keys` |
| Frontend | `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build` |
| Python lint (correctness rules, `backend/ruff.toml`) | `cd backend && .venv/Scripts/python.exe -m ruff check .` |
| Demo glucose data (manual; run `generate_synthetic_datasets` first) | `cd backend/django_app && python manage.py seed_demo_glucose` |
| Backfill ADA status rows (run once after migrate) | `cd backend/django_app && python manage.py backfill_glycemic_status` (`--ping` also refreshes each tier in FastAPI) |
| Migrations check | `cd backend/django_app && python manage.py makemigrations --check --dry-run` |
| Demo up/down | Actions → Demo (dispatch from `main`); rollback = `up` with an older ref. Runs `docker-compose.demo.yml` on the VM via `deploy/remote-deploy.sh`; one-time setup in `deploy/README.md` |

Docker Desktop may be down. Start it with PowerShell: `Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"`.

CI (`.github/workflows/ci.yml`) runs eight jobs (the `django` job also runs ruff, the `frontend` job also runs ESLint): `lock`, `django`, `fastapi`, `contract`, `api-schema` (regenerates the schemas and types and fails on drift), `images` (builds both Docker images), `frontend` (tsc, Vitest, build) and `deploy` (shellcheck, actionlint and the `deploy/tests` scripts).

## Workflow

- Non-trivial work goes spec → plan → implementation (`docs/superpowers/specs`, `docs/superpowers/plans`), one sub-project at a time.
- Work on a branch. Merge only after the PR's CI is green.
- Commit messages and PR descriptions carry **no AI attribution**: no `Co-Authored-By` trailer for an AI, and no "Generated with" line.
