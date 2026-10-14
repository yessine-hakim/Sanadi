# Boundary hardening

Date: 2026-10-14 · Status: draft for review
Project **B** of the architecture cleanup (A removals is merged; C psychology emotion models and fusion follows; D god-file splits ride along with whichever area is touched).

## Goal

Make the seams between the services checkable and single-sourced, so a change on one side of a boundary cannot silently break the other.

**Success criteria**
- A migration that removes or renames a table or column used by FastAPI's literal SQL fails CI, with the file and line.
- The patient-access rule is defined in one Django module; a CI test proves Django's rule and FastAPI's re-implementation give identical answers on the same database for the whole case matrix.
- No `load_dotenv(..., override=True)` remains; an exported environment variable always beats a `.env` file.
- The backend route prefixes appear once in the frontend and both `next.config.mjs` and `proxy.ts` derive from that list.
- The frontend has a test runner with real tests, and CI runs `pnpm test` and `pnpm build` in addition to `tsc`.
- The avatar `.glb` files are stored through Git LFS.

## Decisions (from the owner)

- **Patient-access rule: parity test, shared home.** Keep Django's and FastAPI's implementations (no runtime hop, no JWT claims); move Django's helper to its right home and add a parity test. Rejected: FastAPI calling Django per request (extra hop, FastAPI unusable when Django is down) and embedding links in the JWT (a revoked link would stay valid for the 30-minute token life).
- **Avatars: Git LFS.** Rejected: leaving them (66 MB stays in every clone) and fetch-on-demand (build depends on the network).

## Scope

In: items 1-7 below. Out: splitting god files (project D), the psychology models and TTS (project C), rewriting Git history, the `ProtectedMediaView` per-owner media access (separate hardening), mapping Azure OCR 400/415 errors.

## Design

### 1. `contract` CI job and `backend/contract_tests/`

New directory `backend/contract_tests/` holding tests that need both services. New CI job `contract` in `.github/workflows/ci.yml`: Postgres 16 service (same settings as the `django` job), Python 3.12, install `backend/django_app/requirements.txt` and `backend/fastapi_ai/requirements.txt` plus `pytest`, run `python manage.py migrate --noinput` in `backend/django_app`, then `pytest backend/contract_tests -q` with `DATABASE_URL`, `DJANGO_SECRET_KEY`, `JWT_SHARED_SECRET`, `INTERNAL_API_KEY` set as in the other jobs. A `conftest.py` there puts `backend/django_app` and `backend/fastapi_ai` on `sys.path`, calls `django.setup()` with `DJANGO_SETTINGS_MODULE=core.settings`, and provides a psycopg pool fixture on the migrated database. A `make test` target gains a `contract` step (needs the local Docker database). Existing per-service suites are unchanged.

### 2. Schema-contract test (`test_sql_schema_contract.py`)

- Walk every `*.py` under `backend/fastapi_ai` (excluding tests, `.venv`, `scripts` that are one-off developer tools only if they are not imported by the app; the implementer lists exclusions explicitly), parse with `ast`, and collect every call whose attribute name is `execute` and whose first argument is a string literal (including implicit concatenation and triple-quoted strings).
- Each collected statement runs as `EXPLAIN <sql>` on the migrated database with placeholder values (the right number of `NULL`-compatible parameters, count taken from the `%s` occurrences). `EXPLAIN` without `ANALYZE` plans but does not execute, so write statements are safe. A planning error (undefined table or column) fails the test with `file:line` and the statement.
- Calls whose first argument is not a literal (f-strings, variables) cannot be checked. They are listed in an explicit allowlist `DYNAMIC_SQL = {"path:function": "reason"}`; a new dynamic call that is not in the list fails the test, so the blind spot cannot grow silently.
- Known limit, documented in the file: it proves the tables and columns exist and the statements plan; it does not prove the data semantics.

### 3. Patient-access rule

- Move `can_access_patient_documents`, `parse_patient_pk` and `patient_exists` from `django_app/documents/access.py` to `django_app/users/access.py`. Update every importer (carecircle, clinical, documents, monitoring, nutrition, plus tests) and delete `documents/access.py`. `users/doctor_scope.py` keeps `is_verified_doctor` and `patient_ids_for_doctor`; `users/access.py` imports from it (no new cycle: verify).
- Update FastAPI's `core/patient_access.py` docstring to point at `users/access.py` and the parity test.
- `test_patient_access_parity.py` seeds with Django's ORM, in one transaction rolled back after each case: patient A, patient B, a verified doctor, an unverified doctor, a caregiver, and links `PatientDoctorLink` and `PatientCaregiverLink` in status `accepted` and `pending`. The matrix is actor in {patient self, patient other, verified doctor linked, verified doctor unlinked, unverified doctor linked, caregiver accepted, caregiver pending, caregiver unlinked} against target patients A/B. For each cell the test asserts `can_access_patient_documents(actor, patient)` equals "FastAPI `assert_patient_access(claims, patient_id)` does not raise 403". FastAPI's pool is replaced with the fixture pool via `core.db`'s accessor. Any added case in Django that is not mirrored fails the matrix only if it is in the matrix, so the test file states how to extend it (a new relationship type must add rows).

### 4. Environment loading

Replace every `load_dotenv(..., override=True)` (Django `core/settings.py`, FastAPI `main.py`, and the scripts in `fastapi_ai/scripts/`) with the default `override=False`; align the scripts that already call `load_dotenv(path)` without `override` (no change) and `nutrition/pipeline_nutrition.py:18` (`load_dotenv()` at import): remove it if `core.config` already loads the same file, else give it the same explicit path. Add a hygiene test (in `contract_tests` or the existing FastAPI hygiene test) that fails on `override=True`. The Django and FastAPI behaviour change: a variable exported in the shell or set by compose now wins over `.env`; inside the Docker images there is no `/.env`, so compose behaviour is unchanged.

### 5. One route list for the frontend

A single file `frontend/lib/backend-routes.json` (or `.mjs`, the implementer picks whichever both `next.config.mjs` and `proxy.ts` can import without new tooling and records why) holds the Django routes and FastAPI prefixes. `next.config.mjs` builds its `beforeFiles` rewrites from it (keeping the Django trailing-slash handling), and `proxy.ts` derives both `backendPrefixes` and the matcher exclusion from it. No other list of these prefixes remains in the frontend.

### 6. Frontend tests and CI

Add Vitest (dev dependency, exact version, at least two weeks old) with `pnpm test` (`vitest run`). Tests: the route list is well-formed (every FastAPI prefix has a rewrite, no duplicates, Django routes keep their trailing-slash rule); `proxy.ts` skips every listed backend prefix and still applies the locale handling to a normal page path and to a path that merely starts with a similar word (for example `/screening-info`). CI frontend job: `pnpm install --frozen-lockfile`, `pnpm exec tsc --noEmit`, `pnpm test`, `pnpm build`.

### 7. Avatars on Git LFS

`.gitattributes` gains `frontend/public/3D\ Avatars/*.glb filter=lfs diff=lfs merge=lfs -text` (the space needs the escaped form; verify with `git check-attr`). Convert the 18 tracked files with `git rm --cached` followed by `git add` after `git lfs install --local` (no `git lfs migrate`; history is not rewritten). CI checkout steps that build or test the frontend use `lfs: true`. Owner checklist: enable Git LFS in the Vercel project settings; mind GitHub's LFS bandwidth quota; collaborators run `git lfs install` once.

## Error handling

The new tests fail loudly with file and line. The route-list import fails the build, not at runtime, if the file is malformed.

## Testing

All new behaviour is itself a test: schema contract, access parity, `override=True` hygiene, route list and proxy logic. Verification: run the `contract` tests locally against the Docker Postgres through a throwaway database (never the dev database); both service suites; `pnpm test`, `pnpm build`; `git lfs ls-files` lists the 18 files after the conversion.

## Risks

- The schema test cannot see dynamic SQL; the allowlist makes that visible but does not check it.
- The parity test proves agreement only on the enumerated matrix.
- Moving the access helpers touches six Django apps; the Django suite is the net.
- `override=False` changes precedence for anyone relying on `.env` to beat an exported variable.
- LFS depends on Vercel's LFS setting and GitHub's LFS quota; history still holds the old blobs.
- The contract job installs both requirement sets (including torch), so it is the slowest CI job.
