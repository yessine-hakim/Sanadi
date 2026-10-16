# Asymmetric JWT Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Django signs login and service tokens with an Ed25519 private key that only Django-image containers hold; FastAPI verifies with public keys selected by `kid` and can no longer mint tokens.

**Architecture:** A pure key-loading module (`core/jwt_keys.py`) feeds Django settings; a small `TokenBackend` subclass stamps `kid` and verifies by `kid`, installed on simplejwt's `Token` in `UsersConfig.ready()`. FastAPI's `decode_access_token` reads the unverified header's `kid`, looks the key up in `JWT_PUBLIC_KEYS`, and pins `algorithms=["EdDSA"]`. The private key lives in a new gitignored `backend/jwt-private.env` that compose gives only to `django_app`, `worker`, `beat` (and `migrate` in demo).

**Tech Stack:** Django 5.2, djangorestframework-simplejwt 5.5.1, PyJWT 2.15, `cryptography`, FastAPI, uv workspace, docker compose.

**Spec:** [docs/superpowers/specs/2026-10-16-asymmetric-jwt-design.md](../specs/2026-10-16-asymmetric-jwt-design.md)

## Global Constraints

- Algorithm is the constant `EdDSA` (Ed25519). It is a code constant on the FastAPI side, never a setting. No `JWT_ALGORITHM` variable.
- Env names exactly: `JWT_PRIVATE_KEY` and `JWT_KEY_ID` (only in `backend/jwt-private.env`, Django containers only); `JWT_PUBLIC_KEYS` (in `backend/.env`, both backends; a JSON object mapping `kid` to key).
- Key encoding: every key (private, and each public value in the JSON) is single-line base64 of the PEM bytes (private: unencrypted PKCS8; public: SubjectPublicKeyInfo).
- `JWT_SHARED_SECRET`, `jwt_shared_secret`, `jwt_algorithm` and the `SECRET_KEY` signing fallback are removed everywhere outside `docs/superpowers/` history.
- Service token: `role: "service"`, `user_id` = the patient being processed, lifetime 5 minutes, signed with the same key and `kid`. Access 30 min and refresh 7 days are unchanged.
- Missing keys: Django with `DEBUG` true and no `JWT_PRIVATE_KEY` generates a throwaway in-memory key (kid `dev-ephemeral`) and logs a warning; with `DEBUG` false it raises `ImproperlyConfigured`. FastAPI with empty or malformed `JWT_PUBLIC_KEYS` rejects every token (401) and logs; it still starts.
- No private key, real or test, is ever committed. Tests generate keypairs at runtime.
- Never read `backend/.env`, `backend/litellm.env`, `backend/jwt-private.env*` (live files); only `*.example`. Do not paste raw pytest failure output.
- `load_dotenv` never uses `override=True`.
- Dependencies change only with `uv add --package <name>` run in `backend/`; commit `backend/uv.lock`.
- Commits carry no AI attribution (no `Co-Authored-By`, no "Generated with"). Stage explicit paths only.
- Run Django tests from `backend/django_app` with `../.venv/Scripts/python.exe manage.py test <label>`; FastAPI tests from `backend/fastapi_ai` with `../.venv/Scripts/python.exe -m pytest -q <path>`; contract tests with `make contract`.

## Review Focus

- A token whose `kid` header is missing, a number, a list, or unknown must be a 401 in FastAPI and an invalid-token error in Django, never a 500 (Tasks 1, 2).
- A non-JWT string, an empty bearer value, or a three-part string of garbage must be a 401, never a 500 (Task 2).
- A pre-cutover HS256 access or refresh token must be rejected as an invalid token (Django refresh endpoint answers with its existing invalid-token status, not a 500) (Task 1).
- Malformed `JWT_PUBLIC_KEYS` (bad JSON, JSON that is not an object, bad base64, base64 that is not a PEM key) must make FastAPI reject every token without crashing import or startup; Django must refuse it with `ImproperlyConfigured` (Tasks 1, 2).
- Rotation order: a token under a new `kid` is rejected until its public key is published; tokens under the old `kid` keep verifying after the signer switches (Tasks 1, 3).

---

### Task 1: Django signs with Ed25519 and a `kid`

**Files:**
- Create: `backend/django_app/core/jwt_keys.py`, `backend/django_app/core/jwt_backend.py`, `backend/django_app/core/test_jwt_tokens.py`
- Modify: `backend/django_app/core/settings.py` (lines 11 and 189-190), `backend/django_app/users/apps.py`, `backend/django_app/documents/services/pipeline.py:208-217`, `backend/django_app/documents/tests/test_service_token.py`, `backend/pyproject.toml`/member pyproject + `backend/uv.lock` (via `uv add --package sanadi-django cryptography`)

**Interfaces:**
- Produces, in `core/jwt_keys.py` (pure: imports only stdlib, `cryptography`, `django.core.exceptions.ImproperlyConfigured`; must not import simplejwt or `django.conf`, because settings imports it):
  - `@dataclass(frozen=True) class JwtKeyConfig: private_pem: bytes; key_id: str; public_pems: Mapping[str, bytes]` (`public_pems` always contains `key_id`).
  - `generate_keypair() -> tuple[bytes, bytes]` (private PKCS8 PEM, public SPKI PEM) and `b64(pem: bytes) -> str` (single-line base64).
  - `parse_public_keys(raw: str) -> dict[str, bytes]` (kid to PEM bytes; raises `ValueError` on bad JSON, non-object, bad base64, or a value that is not an Ed25519 public PEM; empty or blank `raw` gives `{}`).
  - `load_jwt_config(environ: Mapping[str, str], debug: bool) -> JwtKeyConfig` implementing the Global Constraints "Missing keys" rule. A malformed `JWT_PRIVATE_KEY` or `JWT_PUBLIC_KEYS`, or `JWT_PRIVATE_KEY` without `JWT_KEY_ID`, raises `ImproperlyConfigured` even when `debug` is true. The public key derived from the private key is stored under `JWT_KEY_ID` and wins over a `JWT_PUBLIC_KEYS` entry with the same kid.
- Produces, in `core/jwt_backend.py` (imports simplejwt; only imported from `ready()` and call sites):
  - `sign(payload: dict) -> str` signs with `settings.JWT_KEY_CONFIG` (read at call time so `override_settings` works), `algorithm="EdDSA"`, `headers={"kid": key_id}`.
  - `class KidTokenBackend(TokenBackend)`: `encode(payload)` calls `sign`; `get_verifying_key(token)` reads the unverified header, requires `kid` to be a `str` present in `settings.JWT_KEY_CONFIG.public_pems`, else raises `jwt.InvalidTokenError`.
  - `install() -> None` sets `Token._token_backend = KidTokenBackend("EdDSA", ...)` (from `rest_framework_simplejwt.tokens`).
- Produces, in settings: `JWT_KEY_CONFIG = load_jwt_config(os.environ, DEBUG)` (after `DEBUG` is defined), and `SIMPLE_JWT["ALGORITHM"] = "EdDSA"`, `SIGNING_KEY` and `VERIFYING_KEY` as the PEM strings of the current key; `SECRET_KEY` is no longer referenced there. Add `load_dotenv(BASE_DIR.parent / "jwt-private.env")` next to the existing `load_dotenv` call (Django only; FastAPI never reads this file).
- Produces: `documents.services.pipeline._get_service_token(user_id: int) -> str` now returns `jwt_backend.sign({"user_id": user_id, "role": "service", exp: now+5min, iat: now})`.

- [ ] **Step 1: Add the dependency.** In `backend/`: `uv add --package sanadi-django cryptography`; `uv lock --check` passes.
- [ ] **Step 2: Write failing tests in `core/test_jwt_tokens.py`** (`SimpleTestCase` unless a DB is needed; keys from `generate_keypair()`, nothing committed):
  - `test_unset_private_key_in_debug_generates_ephemeral_key`: `load_jwt_config({}, True)` gives `key_id == "dev-ephemeral"`, a usable private PEM, and `key_id in public_pems`.
  - `test_unset_private_key_without_debug_raises`: `load_jwt_config({}, False)` raises `ImproperlyConfigured`.
  - `test_malformed_inputs_raise_even_in_debug`: parametrize `JWT_PRIVATE_KEY` = `"not base64!!"`, base64 of `b"hello"`, base64 of a public PEM; `JWT_PUBLIC_KEYS` = `"{bad"`, `"[]"`, `'{"k": "!!"}'`, `'{"k": "<b64 of b\"hello\">"}'`; and a valid private key without `JWT_KEY_ID`. Each raises `ImproperlyConfigured`.
  - `test_current_public_key_is_derived_and_extra_keys_kept`: config with `JWT_PUBLIC_KEYS` listing only an old kid still has both the old kid and the current `key_id` in `public_pems`.
  - `test_access_token_header_and_verification` (`override_settings(JWT_KEY_CONFIG=cfg)`, backend installed): `AccessToken.for_user(user)` encodes with header `alg == "EdDSA"` and `kid == cfg.key_id`, verifies with the public PEM via `jwt.decode(..., algorithms=["EdDSA"])`, and `AccessToken(str(token))` round-trips.
  - `test_token_under_retired_kid_still_decodes_and_unknown_kid_is_rejected`: with a config whose `public_pems` holds old and new kids, a token signed with the old key decodes via `AccessToken(...)`; a token with an unknown kid, no kid, a numeric kid, and a list kid each raise `TokenError`.
  - `test_hs256_tokens_are_rejected`: an HS256 token signed with the public PEM as secret, and one signed with an arbitrary secret, raise `TokenError` in `AccessToken(...)`; and `POST /api/auth/...refresh` (use the refresh route in `core/auth_views.py`; `TestCase`) with an HS256 refresh cookie returns the endpoint's existing invalid-token status (401 expected), not 500.
  - In `documents/tests/test_service_token.py`, replace the HS256 test with: the token verifies with the config's public key and `kid` header, claims are `role == "service"`, `user_id == 7`, and `exp - iat == 300`; it does not verify with an HS256 secret.
- [ ] **Step 3: Run them to see them fail** (`manage.py test core.test_jwt_tokens documents.tests.test_service_token`): FAIL (modules missing).
- [ ] **Step 4: Implement** `core/jwt_keys.py`, `core/jwt_backend.py`, the settings changes, `UsersConfig.ready()` calling `jwt_backend.install()`, and `_get_service_token`. Remove the now unused `import jwt` in `pipeline.py` if nothing else uses it.
- [ ] **Step 5: Run** `manage.py test core documents users` and `manage.py makemigrations --check --dry-run` and `manage.py spectacular --validate --fail-on-warn --file` (to a scratch path; with `DEBUG` default true no key is needed). Expected: PASS.
- [ ] **Step 6: Commit** the explicit paths: `git add backend/django_app/core/jwt_keys.py backend/django_app/core/jwt_backend.py backend/django_app/core/test_jwt_tokens.py backend/django_app/core/settings.py backend/django_app/users/apps.py backend/django_app/documents/services/pipeline.py backend/django_app/documents/tests/test_service_token.py backend/uv.lock backend/django_app/pyproject.toml` then `git commit -m "feat(auth): Django signs JWTs with Ed25519 and a key id"`.

---

### Task 2: FastAPI verifies with `kid`-selected public keys; `service` role

**Files:**
- Modify: `backend/fastapi_ai/core/config.py:18-19`, `backend/fastapi_ai/core/security.py`, `backend/fastapi_ai/extraction/router.py:21`, `backend/fastapi_ai/main.py` (lifespan), `backend/fastapi_ai/tests/conftest.py`, `backend/fastapi_ai/tests/test_extraction_size_limit.py`, `backend/fastapi_ai/pyproject.toml` + `backend/uv.lock` (`uv add --package sanadi-fastapi cryptography`)
- Create: `backend/fastapi_ai/tests/test_security.py`

**Interfaces:**
- Consumes: the key and encoding formats from Task 1 (base64 PEM, JSON `kid` map).
- Produces: `settings.jwt_public_keys: str = ""` (raw `JWT_PUBLIC_KEYS`); `core.security.configured_public_keys() -> dict[str, bytes]` (parses on every call, returns `{}` and logs an error when empty or malformed, never raises); `core.security.log_key_status() -> None` (warning when `configured_public_keys()` is empty), called at the top of `lifespan` in `main.py`; `decode_access_token(token: str) -> dict` as before in signature.
- Produces (test fixture in `tests/conftest.py`): `jwt_signer`, a fixture returning an object with `.token(claims=None, *, kid="test-1", alg="EdDSA", key=None, expires_in=300) -> str`, `.public_b64`, and `.kid`; it generates an Ed25519 keypair at runtime and `monkeypatch.setattr(settings, "jwt_public_keys", json.dumps({kid: public_b64}))`. Default claims `{"role": "patient", "user_id": 1}`. `key=` lets a test sign with a different key or HS256 secret.

- [ ] **Step 1: Add the dependency** (`uv add --package sanadi-fastapi cryptography`) and the `jwt_signer` fixture.
- [ ] **Step 2: Write failing tests in `tests/test_security.py`** (a tiny `FastAPI()` app with routes behind `get_current_claims` and `require_roles("patient")` / `require_roles("service")`, used through `TestClient`; bearer header and `access_token` cookie both exercised once):
  - valid EdDSA token with a known kid passes (200).
  - unknown kid, missing kid, numeric kid (`headers={"kid": 5}`), list kid: 401.
  - HS256 token signed with the public PEM as the HMAC secret (algorithm confusion): 401. `alg: none` unsigned token: 401. Tampered payload: 401. Expired: 401.
  - garbage inputs: `"not-a-jwt"`, `"a.b.c"`, empty bearer value: 401 (never 500).
  - empty `JWT_PUBLIC_KEYS`, and each malformed value (`"{bad"`, `"[]"`, `'{"k":"!!"}'`, `'{"k":"<b64 of hello>"}'`): every token is 401 and no exception escapes.
  - two keys listed: tokens under both kids verify (rotation overlap).
  - role gating: a `service` token is 403 on a `require_roles("patient")` route and 200 on one allowing `service`; `assert_patient_access({"role": "service", "user_id": 1}, 1)` raises `HTTPException` 403.
  - the psychology websocket rejects a bad token: reuse the websocket harness pattern in `tests/test_audit.py` (it already drives `psychology.router`'s socket) and assert the socket is closed for an HS256-forged token.
  - `log_key_status()` logs a warning when keys are empty and nothing when present (`caplog`).
- [ ] **Step 3: Run `pytest -q tests/test_security.py`:** FAIL.
- [ ] **Step 4: Implement.** `config.py`: drop `jwt_shared_secret` and `jwt_algorithm`, add `jwt_public_keys`. `security.py`: module constant `ALGORITHMS = ["EdDSA"]`; `decode_access_token` reads `jwt.get_unverified_header(token)`, requires a `str` kid in `configured_public_keys()`, then `jwt.decode(token, key_pem, algorithms=ALGORITHMS)`; every `jwt.PyJWTError`, and a missing, non-string or unknown kid, raises the existing 401 `HTTPException("Invalid or expired token")`. `extraction/router.py`: `require_roles("patient", "doctor", "service")`. `main.py`: call `log_key_status()` first in `lifespan`.
- [ ] **Step 5: Update `test_extraction_size_limit.py`** to use `jwt_signer` (the two existing tests with a patient token) and add `test_service_token_reaches_the_pipeline` (role `service` gets the sentinel 418).
- [ ] **Step 6: Run the whole FastAPI suite** (`pytest -q`), including `test_event_loop.py` and `test_openapi_dump.py`. Expected: PASS (no OpenAPI schema change expected; if `fastapi.json` drifts, run `make api-schema` and include it).
- [ ] **Step 7: Commit** explicit paths: `git commit -m "feat(auth): FastAPI verifies Ed25519 tokens by key id; service role"`.

---

### Task 3: Key generator and cross-service contract tests

**Files:**
- Create: `scripts/gen_jwt_keys.py`
- Modify: `Makefile` (new `jwt-keys` target and `.PHONY`), `backend/contract_tests/test_jwt_compat.py`

**Interfaces:**
- Consumes: `core.jwt_keys.generate_keypair`, `b64` (Task 1); `core.security.decode_access_token`, `configured_public_keys` (Task 2).
- Produces: `python scripts/gen_jwt_keys.py [--kid KID]` printing exactly these lines to stdout, nothing written to disk: `# backend/jwt-private.env`, `JWT_KEY_ID=<kid>`, `JWT_PRIVATE_KEY=<b64>`, blank line, `# backend/.env (merge into the existing JSON object when rotating)`, `JWT_PUBLIC_KEYS={"<kid>": "<b64>"}`. Default kid is `k` + UTC date `YYYYMMDD`. The script puts `backend/django_app` on `sys.path` to import `core.jwt_keys`. `make jwt-keys` runs it with `backend/.venv/Scripts/python.exe`.

- [ ] **Step 1: Rewrite `test_jwt_compat.py`** keeping `test_no_backend_module_imports_retired_jwt_library` unchanged. Replace the shared-secret fixture with an autouse fixture that generates keypairs `old` and `new`, sets Django's `JWT_KEY_CONFIG` via `django.test.override_settings` (a config signing with `old`), and sets `fastapi_settings.jwt_public_keys` via `monkeypatch`. Tests:
  - `test_django_service_token_verifies_in_fastapi`: `decode_access_token(_get_service_token(7))` has `user_id == 7` and `role == "service"`.
  - `test_simplejwt_access_token_verifies_in_fastapi`: `AccessToken.for_user(User(id=5))`.
  - `test_tampered_expired_wrong_kid_and_hs256_tokens_are_401`: tampered payload (flip a payload character, as the existing test does), expired EdDSA token, token signed by a key whose kid FastAPI does not list, HS256 token with the public PEM as secret; each raises `HTTPException` 401.
  - `test_rotation_publish_public_key_before_switching_signer`: with FastAPI listing only `old`, a token minted after Django switches to `new` is 401; after FastAPI lists both, it verifies; a token minted earlier under `old` still verifies; Django (with `public_pems` holding both) also decodes the old token after the switch.
  - `test_generator_output_loads_in_both_services`: run the script with `subprocess` (`sys.executable`, `--kid t1`), parse the printed `KEY=value` lines, assert `core.jwt_keys.load_jwt_config` on those values and `core.security.configured_public_keys` on the printed `JWT_PUBLIC_KEYS` both succeed and agree on the kid, and that a token signed by the printed private key verifies in FastAPI.
- [ ] **Step 2: Run `make contract`:** FAIL (script missing).
- [ ] **Step 3: Implement** the script and the Makefile target (`jwt-keys:` runs `backend/.venv/Scripts/python.exe scripts/gen_jwt_keys.py`).
- [ ] **Step 4: Run `make contract`** (needs Docker Desktop and `make db-up`). Expected: PASS.
- [ ] **Step 5: Commit:** `git add scripts/gen_jwt_keys.py Makefile backend/contract_tests/test_jwt_compat.py` then `git commit -m "feat(auth): key generator and Django/FastAPI JWT contract tests"`.

---

### Task 4: Env files, compose isolation, deploy and CI wiring

**Files:**
- Create: `backend/jwt-private.env.example`, `backend/fastapi_ai/tests/test_jwt_deploy_config.py`
- Modify: `docker-compose.yml` (django_app, worker, beat `env_file`), `docker-compose.demo.yml` (migrate, django_app, worker, beat `env_file`), `.gitignore`, `backend/.dockerignore`, `backend/.env.example` (line 25-26), `backend/.env.demo.example` (line 22), `deploy/push-env.sh`, `.github/workflows/ci.yml` (remove the four `JWT_SHARED_SECRET: ci-only` lines), `scripts/start_backends_local.bat`

**Interfaces:**
- Consumes: env names from Global Constraints.
- Produces: file name conventions: local dev private file `backend/jwt-private.env`; demo private file `backend/jwt-private.env.demo` (mirrors `.env.demo`), pushed to the VM as `sanadi/backend/jwt-private.env`. Both are gitignored; `.dockerignore` lists `jwt-private.env` and `jwt-private.env.demo`.

- [ ] **Step 1: Write failing tests in `test_jwt_deploy_config.py`** (same style as `test_litellm_config.py`, parsing both compose files with `yaml`; normalize `env_file` from str or list):
  - `test_only_django_image_services_get_the_private_key_file`: in both compose files, `django_app`, `worker`, `beat` (and `migrate` in demo) have `./backend/jwt-private.env` in `env_file` after `./backend/.env`; `fastapi_ai`, `litellm` and any other service do not.
  - `test_private_key_files_are_gitignored_and_dockerignored`: `.gitignore` lines include `backend/jwt-private.env` and `backend/jwt-private.env.demo`; `backend/.dockerignore` lines include `jwt-private.env` and `jwt-private.env.demo`.
  - `test_private_example_holds_only_private_vars`: `jwt-private.env.example` keys are exactly `{"JWT_KEY_ID", "JWT_PRIVATE_KEY"}`.
  - `test_app_env_examples_have_public_keys_and_no_private_material`: `.env.example` and `.env.demo.example` have a `JWT_PUBLIC_KEYS=` line and neither `JWT_SHARED_SECRET` nor `JWT_PRIVATE_KEY`.
  - `test_push_env_copies_the_private_file_with_mode_600`: `deploy/push-env.sh` text contains `backend/jwt-private.env.demo:sanadi/backend/jwt-private.env` and the `chmod 600` line includes `jwt-private.env`.
  - `test_ci_has_no_shared_secret`: `.github/workflows/ci.yml` text has no `JWT_SHARED_SECRET`.
- [ ] **Step 2: Run:** FAIL.
- [ ] **Step 3: Implement** the edits listed in Files. Compose `env_file` becomes a two-item list; do not touch `fastapi_ai`. `.env.example` replaces the JWT block with a comment pointing to `make jwt-keys` and `JWT_PUBLIC_KEYS=`. `jwt-private.env.example` carries placeholders and a comment that only Django containers read it. `start_backends_local.bat` prints a warning (not an error) when `backend\jwt-private.env` is missing, saying Django will use a throwaway key and FastAPI will reject its tokens until `make jwt-keys` is run.
- [ ] **Step 4: Validate:** `pytest -q tests/test_jwt_deploy_config.py tests/test_litellm_config.py`; `docker compose config -q` and `docker compose -f docker-compose.demo.yml config -q` are skipped if the private files are absent (they are required by compose); note it in the report. Run the `deploy/tests/*.sh` scripts if bash and shellcheck are available.
- [ ] **Step 5: Commit:** explicit paths, `git commit -m "feat(deploy): isolate the JWT private key to Django containers"`.

---

### Task 5: Documentation and final sweep

**Files:**
- Modify: `AGENTS.md`, `backend/ARCHITECTURE.md` (section 2 table row and the "FastAPI verifies the same tokens" paragraph), `README.md` (environment variables section), `backend/README.md` (setup steps), `deploy/README.md` (env step), `docs/superpowers/specs/2026-10-16-asymmetric-jwt-design.md` (status line), `docs/superpowers/specs/2026-10-14-platform-upgrade-roadmap.md` if it lists 5b status

**Interfaces:** none produced.

- [ ] **Step 1: Edit docs.**
  - `AGENTS.md`: phase 5 list marks 5b implemented with spec and plan links; add the architecture rule (Django alone signs, EdDSA with `kid`, FastAPI verify-only with `JWT_PUBLIC_KEYS`, private key only in `backend/jwt-private.env` for Django-image services, rotation order: publish the new public key, then switch `JWT_KEY_ID` and `JWT_PRIVATE_KEY`, then drop the old public key after 7 days); add `backend/jwt-private.env` and `backend/jwt-private.env.demo` to the never-read list; add `make jwt-keys` to the Commands table.
  - `backend/ARCHITECTURE.md` section 2: algorithm row now Ed25519 (`EdDSA`) with `kid`; replace the shared-secret sentence with the verify-only description, the `service` role for the extraction call.
  - `README.md` and `backend/README.md`: a setup step "run `make jwt-keys`, paste the private part into `backend/jwt-private.env` and the public line into `backend/.env`"; local runs without it get a throwaway Django key and FastAPI 401s.
  - `deploy/README.md`: create `backend/jwt-private.env.demo` from the example (with demo keys from `make jwt-keys`), `push-env.sh` copies it; first deploy logs everyone out once; the rotation procedure in four lines.
  - Spec status line becomes "implemented (phase 5b)".
- [ ] **Step 2: Sweep.** `grep -rn "JWT_SHARED_SECRET\|jwt_shared_secret\|jwt_algorithm" .` excluding `docs/superpowers/`, `node_modules`, `.venv` and live env files returns nothing. `git status` shows no `*.env` file staged.
- [ ] **Step 3: Full verification.** Django `manage.py test`, FastAPI `pytest -q`, `make contract`, `make api-schema` then `git status --porcelain frontend/lib/api` is empty, `cd frontend && pnpm test && pnpm exec tsc --noEmit`. Report pass/fail counts, no raw failure output.
- [ ] **Step 4: Commit:** `git commit -m "docs: asymmetric JWT (phase 5b) setup, rotation and rules"`.

---

## Owner checklist before merge (not run by agents)

The six manual steps in the spec's "Testing and CI" section (key generation and login, document processing through the `service` token, header inspection, FastAPI-without-keys 401, rotation drill, demo VM check that `fastapi_ai` has no `JWT_PRIVATE_KEY`).
