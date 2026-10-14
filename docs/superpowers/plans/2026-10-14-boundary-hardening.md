# Boundary Hardening and Request-Path Performance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Django/FastAPI/Next.js seams checkable and single-sourced, keep inference off the FastAPI event loop, use one DB pool, and ship CPU-only torch.

**Architecture:** Small independent hardening changes in dependency order (env loading first, because the new contract tests rely on an exported `DATABASE_URL` beating `.env`), then a new `backend/contract_tests/` suite and CI job for the two cross-service tests (SQL schema contract, patient-access parity), then Docker and frontend work.

**Tech Stack:** Django 5, FastAPI, psycopg + psycopg_pool, pytest, `ast`, uv, GitHub Actions, Next.js 16 + Vitest (pnpm, Node 22).

**Spec:** `docs/superpowers/specs/2026-10-14-boundary-hardening-design.md`

## Global Constraints

- **Never run any of this against the dev database.** `manage.py migrate`, the contract tests and any seeding use a throwaway database only (name ending `_contract`). Never read, create, edit or stage `backend/.env`, `backend/litellm.env` or the live `litellm_config.yaml`. Subagents never run `migrate` against the database in `backend/.env`.
- Commit messages carry no Claude/Co-Authored-By attribution.
- Commands: FastAPI `cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q`; Django `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test`; frontend `cd frontend && pnpm exec tsc --noEmit`, `pnpm test`, `pnpm build` (if tsc/build trip on stale untracked `.next/types`, delete only `frontend/.next/types` and `frontend/.next/dev/types`; revert any rewrite of tracked `next-env.d.ts`).
- Pool budget: FastAPI `db_pool_max_size` default 8; Django 2 workers x 8 threads with `conn_max_age=600`; PostgreSQL default 100 connections.
- Production is CPU-only: Docker image and CI install torch with `uv pip install --torch-backend cpu`; `requirements.txt` stays plain.
- The avatar `.glb` files stay in git untouched. Do not add Git LFS.
- Vitest version: an exact release at least two weeks old (verify on npm).

## Review Focus

- The contract tests must refuse to run against a database whose name does not end in `_contract` (no CI exception: the CI job names its database `sanadi_contract`), and the parity test must delete every row it created even when an assertion fails (Tasks 5, 6).
- After `override=False`, an exported `DATABASE_URL` must beat a `.env` file for both Django and FastAPI (Task 1).
- A frontend path that merely starts with a backend word (`/screening-info`, `/apiary`) must get locale handling, not be proxied or skipped; the current matcher regex excludes on the bare prefix (Task 8).
- A route turned from `async def` to `def` must not still contain `await` (Task 3), and the WebSocket emotion stream must stay `async`.
- Unverified doctor linked to a patient, and pending caregiver link, must be denied by BOTH Django and FastAPI (Task 6).

---

### Task 1: `load_dotenv` never overrides the environment

**Files:**
- Modify: `backend/django_app/core/settings.py:9`, `backend/fastapi_ai/main.py:10`, `backend/fastapi_ai/scripts/clear_patient_memory_qdrant.py:33`, `backend/fastapi_ai/scripts/embed_psychology_qdrant.py:30`, `backend/fastapi_ai/scripts/run_sanadi_evaluation.py:17`, `backend/fastapi_ai/nutrition/pipeline_nutrition.py:18` (and the test shim that no-ops it: `backend/fastapi_ai/tests/test_nutrition_gateway.py:15-24`)
- Test: `backend/fastapi_ai/tests/test_no_direct_model_calls.py` (the existing hygiene guard module)

**Interfaces:**
- Produces: no `load_dotenv(..., override=True)` anywhere under `backend/`; `nutrition/pipeline_nutrition.py` has no import-time `load_dotenv()` if `core.config` already loads the same file (verify by reading how `core/config.py` gets `.env`; otherwise give it the explicit backend `.env` path without override).

- [ ] **Step 1: Write the failing test** `test_no_load_dotenv_override_true` in the hygiene module: scan tracked `*.py` under `backend/` (reuse the module's file walker) for `load_dotenv(` calls whose text contains `override=True` (a regex over the call on one line is enough; the implementer handles multi-line calls with a small AST check) and assert none; add a planted-case test in a tmp dir.
- [ ] **Step 2: Run to verify failure:** `pytest tests/test_no_direct_model_calls.py -q` → FAIL listing the call sites above.
- [ ] **Step 3: Remove `override=True` from each call** (default `override=False`). For `pipeline_nutrition.py` remove the import-time `load_dotenv()` and the now-unneeded shim in `test_nutrition_gateway.py` if `core.config` covers it; otherwise keep both and only fix the path. Do not touch the `.env` files.
- [ ] **Step 4: Run both full suites** → PASS. Add a note in the commit body that an exported variable now beats `.env`.
- [ ] **Step 5: Commit:** `git commit -m "fix: environment variables beat .env; stop override=True in dotenv loading"`

---

### Task 2: One FastAPI database pool

**Files:**
- Delete: `backend/fastapi_ai/psychology/db.py`
- Modify: `backend/fastapi_ai/core/db.py`, `backend/fastapi_ai/core/config.py` (add `db_pool_max_size: int = 8`), `backend/fastapi_ai/main.py:83,132`, `backend/fastapi_ai/psychology/service.py:1501`
- Test: `backend/fastapi_ai/tests/test_db_pool.py` (create)

**Interfaces:**
- Consumes: `core.db.get_connection_pool() -> ConnectionPool | None`, `core.db.close_pool() -> None`.
- Produces: `core.config.settings.db_pool_max_size: int`; no module `psychology.db`.

- [ ] **Step 1: Write the failing tests** in `tests/test_db_pool.py`: `test_psychology_has_no_second_pool` (`importlib.util.find_spec("psychology.db") is None`); `test_pool_size_comes_from_settings` (monkeypatch `settings.db_pool_max_size = 3`, a fake `psycopg_pool.ConnectionPool` class recorded via `monkeypatch.setitem(sys.modules, ...)` or patching `core.db`'s import point, reset `core.db._pool`/`_pool_failed`; assert `max_size == 3`); `test_close_pool_is_idempotent`.
- [ ] **Step 2: Run to verify failure** (FAIL: `psychology.db` exists, no setting).
- [ ] **Step 3: Implement.** `core/db.py`: `max_size=settings.db_pool_max_size`; docstring/comment fixes: remove "Supabase" wording, keep `prepare_threshold=None` with the accurate reason (production may sit behind a transaction-pooling proxy such as PgBouncer or Supabase's pooler). Delete `psychology/db.py`; point `main.py` (shutdown `close_pool`, `/health/psychology`) and `psychology/service.py:1501` at `core.db`. Grep for any other `psychology.db` import first (tests included) and update.
- [ ] **Step 4: Run both suites** → PASS.
- [ ] **Step 5: Commit:** `git commit -m "refactor: a single FastAPI connection pool sized from settings"`

---

### Task 3: Keep inference and blocking I/O off the event loop

**Files:**
- Modify: the router modules `backend/fastapi_ai/clinic/router.py`, `screening/router.py`, `nutrition/router.py`, `agent/router.py`, `extraction/router.py` (and the service functions they call only if a sync wrapper is needed)
- Test: `backend/fastapi_ai/tests/test_event_loop.py` (create)

**Interfaces:**
- Produces: every route that runs CPU-bound model code or sync psycopg/`requests`/OpenCV is a plain `def` or offloads with `await asyncio.to_thread(...)`; WebSocket and pure-await routes stay `async`.

- [ ] **Step 1: Write the failing tests** in `tests/test_event_loop.py`:
  - `test_async_routes_do_not_call_blocking_code`: parse every `*router*.py` with `ast`; for each `async def` decorated as a route (decorator attribute in {get, post, put, delete, patch, websocket skipped}) walk its body excluding nested `def`/`lambda`, and fail if it calls a name or attribute in `{"predict", "infer", "connection", "sleep", "get", "post"}` when the receiver is `requests`/`time`/a model service/`pool`, or any `cv2.*`, unless the call is the argument of `to_thread`/`run_in_threadpool`; an explicit `ALLOWED = {"module:function": "reason"}` dict starts empty and the implementer fills it only for justified cases.
  - `test_health_answers_during_a_slow_inference`: with `httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app))`, monkeypatch the tongue (or DFU) service `predict` to `time.sleep(0.5)` and return a fake prediction, start the inference request as a task, then `await client.get("/health")` and assert it returns 200 in under 0.2 s (use `time.perf_counter`).
- [ ] **Step 2: Run to verify failure:** `pytest tests/test_event_loop.py -q` → FAIL naming the offending routes (they are the work list).
- [ ] **Step 3: Convert each offending route.** If the body has no `await`, change `async def` to `def`. If it awaits something (for example the extraction route awaiting Azure) keep `async def` and wrap only the synchronous heavy calls in `await asyncio.to_thread(...)`. Never make a route `def` that still contains `await` (syntax error; check every converted body).
- [ ] **Step 4: Run to verify pass**, then the full FastAPI suite (existing route tests keep passing because FastAPI hides the difference).
- [ ] **Step 5: Commit:** `git commit -m "perf: run model inference and blocking I/O off the event loop"`

---

### Task 4: Move the patient-access helpers to `users/access.py`

**Files:**
- Move: `backend/django_app/documents/access.py` → `backend/django_app/users/access.py` (`git mv`; keep the content)
- Modify importers: `carecircle/views.py:15-16`, `clinical/views.py:8`, `documents/views.py:15` (relative `.access`), `monitoring/views.py:15-16`, `nutrition/views.py:35-36`, `documents/tests/test_access_helpers.py:5`, `users/test_doctor_verification.py:9`; and `backend/fastapi_ai/core/patient_access.py:63` (docstring path)
- Test: the two existing test files above (they must keep passing from the new path)

**Interfaces:**
- Produces: `users.access` exporting exactly `can_access_patient_documents(actor, patient_pk) -> bool`, `parse_patient_pk`, `patient_exists`, `parse_int`, `resolve_patient_scope` (same signatures as today); no `documents/access.py`.

- [ ] **Step 1: Write the failing test change first:** point `documents/tests/test_access_helpers.py` and `users/test_doctor_verification.py` at `users.access`; run them → FAIL (ImportError).
- [ ] **Step 2: `git mv` the module; update every importer**; confirm no circular import (`users.access` imports `users.doctor_scope` and `users.models` only; if it imports `documents`, break the cycle by inline imports). `git grep -n "documents.access\|from .access" -- backend` must print nothing.
- [ ] **Step 3: Update the FastAPI docstring** in `core/patient_access.py` to say it mirrors `django_app/users/access.py` and is pinned by `backend/contract_tests/test_patient_access_parity.py`.
- [ ] **Step 4: Run the Django suite and `makemigrations --check --dry-run`** → PASS; run the FastAPI suite.
- [ ] **Step 5: Commit:** `git commit -m "refactor: patient-access helpers live in users.access"`

---

### Task 5: `contract_tests` scaffold, CI job, and the SQL schema-contract test

**Files:**
- Create: `backend/contract_tests/__init__.py`, `backend/contract_tests/conftest.py`, `backend/contract_tests/test_sql_schema_contract.py`, `backend/contract_tests/README.md` (how to run locally, three lines)
- Modify: `.github/workflows/ci.yml` (new `contract` job), `Makefile` (new `contract` target; `test` gains it), `backend/ARCHITECTURE.md` (§ shared database: point at the contract tests; remove the "known simplification" row that said nothing validates the schema)

**Interfaces:**
- Produces (`conftest.py`): fixture `contract_db_url -> str` (from `DATABASE_URL`; the test session aborts with a clear message unless the database name ends with `_contract`; there is no CI exception, the CI job's database is named `sanadi_contract`); `django.setup()` with `DJANGO_SETTINGS_MODULE=core.settings` and `sys.path` containing `backend/django_app` and `backend/fastapi_ai`; fixture `pg_pool` yielding a `psycopg_pool.ConnectionPool` on that URL and monkeypatching `core.db.get_connection_pool` to return it.
- Produces (`test_sql_schema_contract.py`): constant `DYNAMIC_SQL: dict[str, str]` (path:function → reason), starts empty and is filled with exactly what the scan finds that cannot be checked.

- [ ] **Step 1: Write the failing tests:**
  - `test_contract_refuses_a_non_contract_database` (unit-test the guard function with names `sanadi`, `sanadi_contract`, query-string and trailing-slash variants, a missing URL, and `CI` set to any value alongside a non-contract URL, all refused).
  - `test_every_literal_sql_statement_plans_against_the_migrated_schema`: parse every non-test `*.py` under `backend/fastapi_ai` (skip `.venv`, `tests/`, `tmp/`; skip `scripts/` and `evaluation/` only if they do not `import` from app modules — the implementer lists exclusions in the file with reasons), collect `Call(func=Attribute(attr="execute"))` whose first arg is a string literal (handle implicit concatenation and `JoinedStr` as dynamic); for each statement run `EXPLAIN <sql>` with `%s` replaced by `NULL` casts where needed (`NULL` works for most; if a statement fails only on a type issue use `%s` replaced by a typed placeholder), inside a `ROLLBACK`ed transaction; failures report `path:line` and the statement.
  - `test_dynamic_sql_is_explicitly_allowlisted`: every non-literal `execute` call found must be a key of `DYNAMIC_SQL`, and every key must still exist (no stale allowlist).
  - `test_scan_finds_the_known_files` (guards the scanner itself): the set of files with checked statements includes `agent/data_access.py`, `core/patient_access.py`, `monitoring/services/persistence.py`, `psychology/repositories.py`.
- [ ] **Step 2: Run locally on a throwaway database** (create `sanadi_contract` in the Docker Postgres container with `docker exec sanadi-db psql -U sanadi -c "CREATE DATABASE sanadi_contract"`; run `DATABASE_URL=postgresql://sanadi:sanadi@localhost:5432/sanadi_contract python manage.py migrate --noinput` then `pytest backend/contract_tests -q`); expected RED first (the module or scanner not written), then GREEN.
- [ ] **Step 3: Implement the scaffold and tests.** `conftest.py` also provides `pytest_configure` that fails fast with the guard message.
- [ ] **Step 4: CI job `contract`:** `services.postgres` identical to the django job but `POSTGRES_DB: sanadi_contract`; steps: checkout, setup-python 3.12 (cache pip), `pip install uv pytest`, `uv pip install --system --torch-backend cpu -r backend/django_app/requirements.txt -r backend/fastapi_ai/requirements.txt`, `python manage.py migrate --noinput` (working dir `backend/django_app`), `python -m pytest backend/contract_tests -q`; env `DATABASE_URL=postgresql://sanadi:sanadi@localhost:5432/sanadi_contract`, `DJANGO_SECRET_KEY`, `JWT_SHARED_SECRET`, `INTERNAL_API_KEY` as `ci-only`. Makefile target `contract` creates the throwaway DB if missing (`docker exec` as above), migrates it and runs the tests; keep the dev database untouched.
- [ ] **Step 5: Verify** the Django and FastAPI suites still pass and `docker compose`/YAML parse (`python -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))"`). **Commit:** `git commit -m "test: cross-service SQL schema contract and a contract CI job"` (the commit includes docs; confirm no env file is staged).

---

### Task 6: Patient-access parity test

**Files:**
- Create: `backend/contract_tests/test_patient_access_parity.py`

**Interfaces:**
- Consumes: Task 4 `users.access.can_access_patient_documents`; FastAPI `core.patient_access.assert_patient_access(claims: dict, patient_id: int) -> None` (raises `fastapi.HTTPException` 403); Task 5 `pg_pool` fixture.

- [ ] **Step 1: Write the test.** Seed with Django's ORM, committed (the FastAPI pool uses its own connections, so a rolled-back transaction would be invisible): users `patient_a`, `patient_b`, `doctor_verified`, `doctor_unverified`, `caregiver`; `DoctorProfile` with `is_verified` True/False; `PatientDoctorLink` linking each doctor to patient A; `PatientCaregiverLink` with status `accepted` for caregiver↔A and, for a second caregiver, `pending`. Use a unique username prefix per run; a `finally` block (fixture teardown) deletes every created row even when an assertion fails. Matrix actors × targets: patient self, patient other, verified doctor linked, verified doctor unlinked (target B), unverified doctor linked, caregiver accepted, caregiver pending, caregiver unlinked; for each cell assert `bool(can_access_patient_documents(actor, patient_pk)) == (assert_patient_access(claims, patient_pk) does not raise 403)` where `claims = {"user_id": actor.pk, "role": actor.role}`. The test file's docstring states how to extend the matrix when a relationship type is added.
- [ ] **Step 2: Run on the throwaway database;** expected GREEN if both implementations agree. To prove the test can fail, temporarily break one side locally (for example remove `AND d.is_verified` in `core/patient_access.py`), see RED, then revert before committing (do not commit the break).
- [ ] **Step 3: Verify cleanup:** after the run, `SELECT count(*) FROM users_user WHERE username LIKE '<prefix>%'` is 0 on the throwaway database.
- [ ] **Step 4: Commit:** `git commit -m "test: Django and FastAPI patient-access rules agree on a case matrix"`

---

### Task 7: CPU-only torch in the FastAPI image

**Files:**
- Modify: `backend/fastapi_ai/Dockerfile:18-19` (the `uv pip install` line)
- Test: `backend/fastapi_ai/tests/test_dockerfile_cpu_torch.py` (create)

- [ ] **Step 1: Write the failing test:** read the Dockerfile text, assert the `uv pip install` line contains `--torch-backend cpu` and that no `--extra-index-url` points at a CUDA index.
- [ ] **Step 2: Run** → FAIL. **Step 3: Add `--torch-backend cpu`** to the install line; keep the rest.
- [ ] **Step 4: If Docker is available, build** `docker build -t sanadi-fastapi-cpu-check backend/fastapi_ai` and run `docker run --rm sanadi-fastapi-cpu-check python -c "import torch; print(torch.version.cuda); import importlib.metadata as m; print([d.metadata['Name'] for d in m.distributions() if d.metadata['Name'].lower().startswith('nvidia')])"`; expected `None` and `[]`; note the image size versus `docker images` of any previous build if one exists locally; remove the check image afterwards. If Docker or the network is unavailable, say so in the report.
- [ ] **Step 5: Commit:** `git commit -m "build: install CPU-only torch in the FastAPI image"`

---

### Task 8: One frontend route list, Vitest, and a stricter CI job

**Files:**
- Create: `frontend/lib/backend-routes.json`, `frontend/lib/backend-routes.ts`, `frontend/vitest.config.ts`, `frontend/lib/backend-routes.test.ts`, `frontend/proxy.test.ts`
- Modify: `frontend/next.config.mjs`, `frontend/proxy.ts`, `frontend/package.json` (scripts `test`, devDependency `vitest` at the pinned version), `frontend/pnpm-lock.yaml`, `.github/workflows/ci.yml` (frontend job: `pnpm test`, `pnpm build` after `tsc`)

**Interfaces:**
- Produces (`backend-routes.json`): `{"django": [{"source": "/api/auth/:path*", "destination": "/api/auth/:path*/"}, ...], "fastapi": ["screening", "nutrition", "psychology", "clinic", "monitoring", "extraction", "wellness", "agent"], "extraRoot": ["health"]}` carrying exactly today's routes (Django: `/api/auth`, `/api/v1`, `/admin`, `/media` with the current trailing-slash behaviour; FastAPI prefixes minus `kids`).
- Produces (`backend-routes.ts`): `backendRewrites(): {source:string; destination:string}[]` taking base URLs from arguments, `isBackendPath(pathname: string): boolean` (true for a listed prefix followed by `/` or end of string; `/health`), and `intlMatcher: string` (the matcher regex source with a segment boundary: `(?!(?:...)(?:/|$))`).

- [ ] **Step 1: Write the failing tests** (Vitest): `backend-routes.test.ts` — every FastAPI prefix yields a rewrite to `${FASTAPI_URL}/<prefix>/:path*`, no duplicate sources, Django `/api/auth` keeps its trailing-slash destination, `isBackendPath("/screening/x")` true, `isBackendPath("/screening")` true, `isBackendPath("/screening-info")` false, `isBackendPath("/apiary")` false, `isBackendPath("/health")` true, `isBackendPath("/healthy")` false; `intlMatcher` compiled as a RegExp rejects `/screening/x` and accepts `/screening-info` and `/dashboard`. `proxy.test.ts` — with `next-intl/middleware` mocked, `proxy(new NextRequest(".../screening/x"))` calls `NextResponse.next()` and not the intl middleware; a normal page path calls the intl middleware.
- [ ] **Step 2: Run `pnpm test`** → FAIL (no runner/files). Add Vitest, its config (`environment: "node"`, alias `@` → project root to match tsconfig), and the `test` script.
- [ ] **Step 3: Implement.** `next.config.mjs` builds its `beforeFiles` from the JSON (import it with `readFileSync(new URL(...))` + `JSON.parse` so it works in Node 22 without import attributes, and keep the `BACKEND_URL`/`FASTAPI_URL` env defaults); `proxy.ts` uses `isBackendPath` and exports its `config.matcher` built from `intlMatcher`; delete both old hard-coded lists and the regex. The page-path behaviour for existing pages must not change (add one test per existing top-level route group: `/`, `/login`, `/dashboard`, `/en/dashboard`).
- [ ] **Step 4: Run** `pnpm exec tsc --noEmit`, `pnpm test`, `pnpm build` → all pass; update CI frontend job to run the same three after `pnpm install --frozen-lockfile`.
- [ ] **Step 5: Commit:** `git commit -m "refactor: one backend route list for Next config and proxy; add Vitest and build to CI"`

---

### Task 9: Docs and final verification

**Files:**
- Modify: `backend/ARCHITECTURE.md`, `README.md`, `backend/README.md` (how to run `make contract`, the pool/env/CPU facts), `docs/superpowers/` is not edited

- [ ] **Step 1: Update docs:** the shared-database section describes the contract tests (schema contract, access parity, how to extend); the env note says exported variables beat `.env`; the Docker note says CPU-only torch; add a short "Performance rules" list (no blocking calls in `async def`, one pool, no `--workers`).
- [ ] **Step 2: Full verification:** both service suites; `make contract` against the throwaway DB (or CI-equivalent commands); `pnpm exec tsc --noEmit`, `pnpm test`, `pnpm build`; `python -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))"`; `git grep -n "psychology.db\|documents.access\|override=True" -- backend` prints nothing outside tests that assert absence; `git status --short` shows no `.env`, `litellm.env` or live `litellm_config.yaml`.
- [ ] **Step 3: Commit:** `git commit -m "docs: describe the contract tests, performance rules and CPU-only image"`

---

## Owner checklist (after merge)

1. Create the throwaway database locally once: `docker exec sanadi-db psql -U sanadi -c "CREATE DATABASE sanadi_contract"`, then `make contract`.
2. A `.env` value no longer overrides an exported variable; if you relied on that, unset the shell variable.
3. Rebuild the FastAPI image (CPU wheels) and redeploy; image size should drop.
4. Follow-up projects not done here: background jobs for long document/plan work (project E), frontend performance pass, Django pagination audit, GPU hardware if you ever want it.

## Self-review

- **Spec coverage:** contract CI job and tests (T5, T6), access move (T4), `override` (T1), route list + Vitest + CI (T8), event loop (T3), one pool (T2), CPU torch (T7), docs (T9). Spec success criteria map to T9 Step 2.
- **Names:** `users.access`, `core.db.get_connection_pool`, `settings.db_pool_max_size`, `pg_pool`, `contract_db_url`, `DYNAMIC_SQL`, `isBackendPath`, `backendRewrites`, `intlMatcher` are used consistently across tasks.
- **Not verified:** the exact SQL the scanner will find (the allowlist is filled by the implementer), the routes that need conversion (the failing test lists them), `uv --torch-backend` behaviour (Task 7 builds it), and Vitest's exact version (checked on npm at implementation time).
