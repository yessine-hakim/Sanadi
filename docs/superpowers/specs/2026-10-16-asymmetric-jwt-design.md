# Asymmetric JWT (phase 5b)

Date: 2026-10-16 · Status: design approved, plan not yet written
Sub-project **5b** of phase 5 of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md). The earlier [brainstorm notes](2026-10-15-data-and-security-hardening-brainstorm.md) stay as history; 5a (pgvector) is a separate later spec and 5c (audit log) is [implemented](2026-10-16-audit-log-design.md).

## Goal

Only Django can mint a login token. Today both backends hold one shared HS256 secret, so a leak from FastAPI (the service that runs models and OCR and handles the most untrusted input) lets an attacker forge a token for any user and role. After this phase FastAPI holds only a public key and can verify tokens, not create them.

**Success criteria**
- Tokens are signed with Ed25519 (`EdDSA`) by Django. FastAPI verifies them with public keys and has no way to sign.
- The private key is present only in Django-image containers (`django_app`, `worker`, `beat`, and `migrate` in the demo compose). The FastAPI container never receives it.
- Verification pins the algorithm to `EdDSA`. An HS256 token (algorithm confusion) and `alg: none` are rejected.
- The key can be rotated without logging everyone out, by publishing the new public key before switching the signer (`kid`).
- The extraction service token carries its own `service` role instead of impersonating a `patient`.
- `JWT_SHARED_SECRET` and its fallback to Django's `SECRET_KEY` are gone.
- A missing or malformed key never degrades to an insecure default in production.

## Decisions (from the owner)

- **Scope:** the architectural path, not only a swap of the algorithm: the private key is isolated from FastAPI, not merely renamed. Rejected: swapping the algorithm while both backends keep reading the same `.env` (the private key would still sit in the FastAPI container, so nothing is gained).
- **Service token:** a distinct `service` role, signed by Django. Rejected: keep minting a `patient`-role token for the extraction call.
- **Key distribution:** environment variables, with a key id (`kid`) for rotation. Rejected: a JWKS endpoint (extra moving part, FastAPI would depend on Django at startup); a single key with no rotation story.
- **Algorithm:** EdDSA (Ed25519). Short keys, fast, no parameter choices. Rejected: RS256 (larger keys, no benefit here).
- **Private key location:** a new gitignored `backend/jwt-private.env`, read only by the Django-image services, the same pattern as `backend/litellm.env`.

## Current state (2026-10-16)

- Django `SIMPLE_JWT` in `backend/django_app/core/settings.py`: `ALGORITHM = "HS256"`, `SIGNING_KEY = os.getenv("JWT_SHARED_SECRET", SECRET_KEY)`. Access lifetime 30 min, refresh 7 days, rotation and blacklist on, cookie auth through `JWTCookieAuthentication`.
- `documents/services/pipeline.py::_get_service_token` mints an HS256 token with `role: "patient"` and a 5-minute life for the call to FastAPI `/extraction/extract`.
- FastAPI `core/security.py::decode_access_token` verifies with `settings.jwt_shared_secret` and `settings.jwt_algorithm` (`core/config.py`). It is used by `get_current_claims` (header or cookie) and by the psychology websocket (`psychology/router.py`). Roles are checked by `core/rbac.py::require_roles`; the extraction route allows `patient` and `doctor`.
- Every service in both compose files reads `./backend/.env`, so one `JWT_SHARED_SECRET` reaches every container. CI sets `JWT_SHARED_SECRET: ci-only` in four jobs.
- The frontend never decodes or verifies tokens; it relies on cookies.
- `backend/contract_tests/test_jwt_compat.py` proves a Django-minted token verifies in FastAPI.
- Installed: `djangorestframework-simplejwt` 5.5.1 and PyJWT 2.15 with `cryptography`. simplejwt accepts `EdDSA` (it allows every algorithm PyJWT lists as needing `cryptography`). It does **not** put a `kid` in the header, and its `TOKEN_BACKEND_CLASS` setting was removed, so the `kid` needs a small shim (see Design 2).

## Scope

**In:**
1. Django signs with Ed25519 and a `kid` header; the shim for the header.
2. FastAPI verifies with a `kid`-selected public key and `algorithms=["EdDSA"]` only.
3. The `service` role, the extraction route accepting it, and `_get_service_token` using it.
4. `backend/jwt-private.env` (new, gitignored), its example file, compose wiring, `push-env.sh`, ignore files.
5. `make jwt-keys` key generator.
6. Removal of `JWT_SHARED_SECRET`, `jwt_shared_secret`, `jwt_algorithm` and the `SECRET_KEY` fallback.
7. Tests, CI changes, docs.

**Out:**
- A JWKS endpoint.
- Automated key rotation (rotation is a documented manual procedure).
- Shorter token lifetimes or a revocation list beyond simplejwt's existing blacklist.
- Changing `X-Internal-Key` (a separate secret that stays as it is).
- Verifying tokens in the frontend or Next.js proxy.

## Design

### 1. Keys and configuration

| Variable | Where | Meaning |
|---|---|---|
| `JWT_PRIVATE_KEY` | `backend/jwt-private.env` only | the Ed25519 private key |
| `JWT_KEY_ID` | `backend/jwt-private.env` only | the `kid` stamped on every token Django signs |
| `JWT_PUBLIC_KEYS` | `backend/.env` (both backends) | JSON object mapping `kid` to public key |

- **Encoding.** PEM is multi-line and awkward in env files on Windows, so each key is stored as single-line base64 of the raw PEM bytes. The generator writes that form and the loaders decode it. (The plan confirms the exact form and handles a `\n`-escaped PEM too if cheap.)
- **`JWT_PUBLIC_KEYS` lists every currently valid key**, which is how rotation works: add the new public key, then change `JWT_KEY_ID`/`JWT_PRIVATE_KEY`, then later remove the old public key once its tokens have expired (refresh tokens live 7 days).
- **`make jwt-keys`** runs a small script that prints a fresh key id, private key and public-keys entry in the formats above. It never writes into an existing env file and never commits anything.
- **Example files.** `backend/jwt-private.env.example` documents the two private variables with placeholders. `backend/.env.example` and `backend/.env.demo.example` drop `JWT_SHARED_SECRET` and gain `JWT_PUBLIC_KEYS`.
- **Ignore files.** `jwt-private.env` goes into `.gitignore` and `backend/.dockerignore` so it is neither committed nor baked into an image.

### 2. Django signing

- `SIMPLE_JWT` sets `ALGORITHM = "EdDSA"`, `SIGNING_KEY` from `JWT_PRIVATE_KEY`, and `VERIFYING_KEY` from the public key for `JWT_KEY_ID`. The `SECRET_KEY` fallback is removed.
- **`kid` header.** A `TokenBackend` subclass overrides `encode` to pass `headers={"kid": JWT_KEY_ID}` to `jwt.encode`. It is installed in `UsersConfig.ready()` by assigning an instance to `Token._token_backend` (a class attribute shared by `AccessToken`, `RefreshToken` and the other token classes). This avoids touching simplejwt itself. If simplejwt's internals make this fragile, the fallback is to subclass the token classes through `AUTH_TOKEN_CLASSES`.
- **Decode in Django** also accepts the old public keys in `JWT_PUBLIC_KEYS`, chosen by `kid`, so a token signed just before a rotation still verifies in Django. (If the shim makes that awkward, Django verifies only with the current key and the rotation procedure keeps the old private key's tokens valid only until expiry; the plan decides, and the spec requirement is that rotation does not log users out.)
- **Service token.** `_get_service_token` is signed with the same key and `kid`, with `role: "service"`, `user_id` set to the patient being processed, and a 5-minute life.

### 3. FastAPI verification

- `core/config.py` loses `jwt_shared_secret` and `jwt_algorithm` and gains `jwt_public_keys` (the parsed `JWT_PUBLIC_KEYS`).
- `decode_access_token` reads the unverified header, takes `kid`, looks it up in `jwt_public_keys`, and calls `jwt.decode(..., key, algorithms=["EdDSA"])`. A missing or unknown `kid`, a different algorithm, `alg: none`, a bad signature or an expired token all raise the same 401 as today. The algorithm list is a constant in the code, not a setting.
- The websocket in `psychology/router.py` uses the same function, so it is covered without changes.
- **Roles.** `require_roles` is unchanged. The extraction route allows `patient`, `doctor` and `service`. No other route lists `service`, so a service token is rejected everywhere else, and `assert_patient_access` treats an unrecognized role as no access (the plan adds an explicit test that `service` falls through to denial in both backends, and in the parity matrix if it is generic enough).
- **Empty `JWT_PUBLIC_KEYS`.** FastAPI logs a warning at startup and rejects every token (fail closed). It does not refuse to start, because health checks and the unauthenticated routes should still work.

### 4. Cutover and deploy

- **Everyone is logged out once.** Existing access and refresh tokens are HS256, which the new backends reject, so every user signs in again on the first deploy. Acceptable for a demo; the spec and `deploy/README.md` say so.
- **Order.** Django and FastAPI deploy together through `remote-deploy.sh`, so there is no window where one signs and the other cannot verify. The first deploy needs both in place: the public key in `backend/.env` and `backend/jwt-private.env` on the VM.
- **Compose.** `env_file` becomes a list for the Django-image services only: `django_app`, `worker`, `beat` and, in the demo compose, `migrate` get `./backend/.env` plus `./backend/jwt-private.env`. `fastapi_ai` keeps only `./backend/.env`. A compose test asserts that no FastAPI service references `jwt-private.env`, mirroring the existing test that LiteLLM does not get `backend/.env`.
- **Files.** `deploy/push-env.sh` copies `jwt-private.env` with mode 600. `AGENTS.md` adds `backend/jwt-private.env` to the never-read list; `backend/ARCHITECTURE.md` section 2 and the env docs describe the new variables.
- **Missing keys.**
  - `JWT_PRIVATE_KEY` unset and `DEBUG` true (which includes `manage.py test`): Django generates a throwaway in-memory key, with a loud warning. Tokens do not survive a restart; development only.
  - `JWT_PRIVATE_KEY` unset or malformed and `DEBUG` false: `ImproperlyConfigured`, Django refuses to start.
  - CI's `migrate` and `spectacular` steps run with `DEBUG` true, so they need no key.

### 5. Testing and CI

- **FastAPI (new `tests/test_security.py`).** Keys come from fixtures; nothing is committed.
  - A valid EdDSA token with a known `kid` passes.
  - An unknown or missing `kid` is a 401.
  - An HS256 token signed with the public key as the secret is rejected (algorithm confusion).
  - `alg: none`, a tampered token and an expired token are rejected.
  - Role gating: `service` is accepted on extraction only; every other route and the patient-access check reject it.
  - The websocket path rejects the same bad tokens.
  - Empty `JWT_PUBLIC_KEYS` rejects every token.
- **Django.**
  - Login issues an EdDSA token whose header carries the configured `kid`.
  - Refresh and blacklist still work.
  - The service token has `role=service`, the patient's `user_id` and a 5-minute lifetime, and verifies with the public key.
  - Missing key with `DEBUG` off raises; with `DEBUG` on, a throwaway key is generated.
  - `test_service_token.py` is updated for the new role.
- **Contract.** `backend/contract_tests/test_jwt_compat.py` is rewritten: a Django-minted token verifies in FastAPI; a tampered, wrong-`kid`, HS256-confusion or expired token fails; rotation works with two public keys, one old and one new.
- **Other existing tests.** `fastapi_ai/tests/test_extraction_size_limit.py` and any test that mints a token with `jwt_shared_secret` move to the key fixture.
- **CI.** `JWT_SHARED_SECRET: ci-only` is removed from the four jobs. No key is committed and none is needed in CI, because tests generate their own.
- **Manual checklist (owner, before merge):**
  1. Run `make jwt-keys`, put the private part in `backend/jwt-private.env` and the public part in `backend/.env`, bring the stack up, log in, and open a document list.
  2. Upload a document and watch it process (this uses the `service` token).
  3. Decode a login cookie at jwt.io offline or with a script: header shows `EdDSA` and the `kid`.
  4. Remove the public key from FastAPI's env and confirm authenticated FastAPI calls return 401.
  5. Rotation drill: add a second key pair, add its public key, switch `JWT_KEY_ID`/`JWT_PRIVATE_KEY`, confirm an existing session still works.
  6. On the demo VM: run `deploy/push-env.sh` with the new file, deploy, and confirm `fastapi_ai` has no `JWT_PRIVATE_KEY` in its environment (`docker compose exec fastapi_ai env`).

## Risks

- **A deploy without the new `jwt-private.env`** leaves Django unable to start. This is intended (fail closed) and is called out in `deploy/README.md`.
- **Key encoding on Windows.** Multi-line PEM in env files is error-prone; hence single-line base64 and the generator.
- **The `kid` shim depends on simplejwt internals** (`Token._token_backend`). A simplejwt upgrade could break it. Mitigation: a Django test asserts the `kid` header, so an upgrade that breaks it fails CI.
- **Rotation is manual.** Forgetting to keep the old public key listed logs users out when the signer changes. The procedure is documented, and the rotation drill is in the checklist.
- **Compromise of a Django container** still exposes the private key. This phase shrinks the blast radius to the Django containers; it does not remove it. A secrets manager is out of scope.
- **Both backends still share `backend/.env`** (database URL, internal key). This phase isolates only the signing key.

## Open items for the plan

- Exact key encoding (single-line base64 vs escaped PEM) and the generator's output format.
- Whether Django should also verify with retired public keys (see Design 2) or only with the current key.
- The precise shape of the `TokenBackend` subclass and where it is installed (`UsersConfig.ready()` is the default).
- Whether the parity matrix gains a `service` row or a separate test covers it.
