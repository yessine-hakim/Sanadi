# Reproducible Builds and One-Click Demo Deploys Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every Python dependency is locked in one uv workspace. A GitHub Actions workflow starts the demo VM, builds an exact green commit, migrates Supabase and serves it over HTTPS, then stops it again.

**Architecture:**
- `backend/` becomes a uv workspace with two non-installable members (`sanadi-django`, `sanadi-fastapi`) and one `uv.lock`. CPU torch is locked for Linux through a marker-scoped index.
- Images build from `backend/` with a cached dependency layer; weights are mounted, not baked.
- A `workflow_dispatch` workflow drives the Azure VM over OIDC and SSH. `deploy/remote-deploy.sh` builds and starts `docker-compose.demo.yml` on the VM, against Supabase's transaction pooler.

**Tech Stack:** uv 0.9.17 workspaces, Python 3.12, Django 5.2 LTS, PyJWT, WhiteNoise, Docker Compose, Caddy, GitHub Actions (OIDC, `azure/login`), Azure CLI, Supabase (Supavisor), bash.

**Spec:** [docs/superpowers/specs/2026-10-14-reproducible-builds-and-demo-cd-design.md](../specs/2026-10-14-reproducible-builds-and-demo-cd-design.md)

## Global Constraints

- uv `0.9.17` everywhere: Dockerfiles (`COPY --from=ghcr.io/astral-sh/uv:0.9.17`) and CI (`setup-uv` with `version: "0.9.17"`).
- Python: `requires-python = ">=3.12,<3.13"`; images stay on `python:3.12-slim`.
- Django: `Django~=5.2`.
- CPU torch: `[[tool.uv.index]] name = "pytorch-cpu"`, `url = "https://download.pytorch.org/whl/cpu"`, `explicit = true`. `torch` and `torchvision` are sourced from it with `marker = "sys_platform == 'linux'"`.
- Every install in CI and Docker uses `--frozen`. Nothing may reference `requirements.txt`, `requirements-eval.txt` or `jose` after this plan.
- New GitHub Actions are pinned to an exact release tag at least two weeks old (verify with `gh api repos/<owner>/<repo>/releases`). Existing `@v4`/`@v5` pins are left as they are.
- Never read `backend/.env`, `backend/litellm.env`, `litellm_config.yaml` or any `.env.demo`. Only `*.example` files may be read.
- Never migrate or test against the dev database `sanadi`. Contract tests use `sanadi_contract` with an explicit `DATABASE_URL`. Never run the demo compose against the local dev `.env`.
- Do not paste raw pytest failure output into reports; summarise it.
- Commits carry no AI attribution (no `Co-Authored-By` for an AI, no "Generated with").
- On Windows dev, the venv becomes `backend/.venv` (Scripts/python.exe). Docker Desktop must be running for Django and contract suites; start it with PowerShell `Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"`.

## Review Focus

1. **Workflow `ref` input reaching a shell on the VM.** A `ref` like `main; rm -rf ~` must never reach `ssh`. The workflow resolves it to a 40-hex SHA and validates it. `remote-deploy.sh` re-validates and refuses anything else before touching git. Pinned in Task 5 (`deploy/tests/remote_deploy_args_test.sh`) and Task 6 (the resolve step).
2. **A code-only change must not reinstall dependencies.** The dependency layer must stay cached when only `.py` files change, or every demo deploy re-downloads torch. Pinned in Task 1, Step 9.
3. **FastAPI warm-up longer than the health wait.** The models load at startup, so the healthcheck needs a `start_period` and the deploy needs a `--wait-timeout` long enough for a cold start on the B4ms (budget 600 s). Pinned in Task 4 (compose values) and Task 5 (script timeout).
4. **An old root `.venv` left on a developer machine.** After the move, the scripts and Makefile must use `backend/.venv` and never silently pick up `<repo>/.venv`. Pinned in Task 1, Step 8 (grep check).
5. **Editing a `pyproject.toml` without updating the lock.** CI must fail. Pinned in Task 1, Step 10 (planted drift).

---

### Task 1: uv workspace, lockfile, and every installer switched to it

**Files:**
- Create: `backend/pyproject.toml`, `backend/django_app/pyproject.toml`, `backend/fastapi_ai/pyproject.toml`, `backend/uv.lock`, `backend/.dockerignore`, `backend/fastapi_ai/tests/test_cpu_torch_lock.py`
- Delete: `backend/requirements.txt`, `backend/django_app/requirements.txt`, `backend/fastapi_ai/requirements.txt`, `backend/fastapi_ai/requirements-eval.txt`, `backend/fastapi_ai/tests/test_dockerfile_cpu_torch.py`
- Modify: `backend/django_app/Dockerfile`, `backend/fastapi_ai/Dockerfile`, `docker-compose.yml` (both `build:` blocks), `.github/workflows/ci.yml`, `scripts/start_backends_local.bat`, `Makefile`, `README.md`, `backend/README.md`, `AGENTS.md`, `backend/fastapi_ai/extraction/evaluation/README.md`, `backend/fastapi_ai/psychology/evaluation/README.md`, `backend/fastapi_ai/core/llm_judge.py` (docstring), `backend/fastapi_ai/scripts/clear_patient_memory_qdrant.py` (error message)

**Interfaces:**
- Produces:
  - workspace members `sanadi-django` (`backend/django_app`) and `sanadi-fastapi` (`backend/fastapi_ai`)
  - groups: `dev` in each member, and `eval` in `sanadi-fastapi`
  - venv `backend/.venv`
  - images built with `context: ./backend` and `dockerfile: <service>/Dockerfile`, with the venv at `/opt/venv` on `PATH`
  - CI job ids `lock`, `django`, `fastapi`, `contract`, `images`, `frontend`
  - later tasks add dependencies with `uv add --package <name>` run in `backend/`

- [ ] **Step 1: Write the failing lock guard `backend/fastapi_ai/tests/test_cpu_torch_lock.py`**

  It replaces `test_dockerfile_cpu_torch.py`. It reads `backend/uv.lock` with `tomllib` and `backend/fastapi_ai/Dockerfile` as text, and tests:
  - `test_lock_has_no_cuda_packages`: no `[[package]]` name starts with `nvidia-` or equals `triton`, and no `torch`/`torchvision` version contains `+cu`.
  - `test_linux_torch_comes_from_cpu_index`: at least one `torch` package entry has `source.registry == "https://download.pytorch.org/whl/cpu"`, and every such entry's `resolution-markers` (if present) only covers `sys_platform == 'linux'`.
  - `test_dockerfile_installs_frozen_from_lock`: the Dockerfile, with comments dropped and backslash continuations folded (keep the existing `_joined` helper), contains `uv sync --frozen`, contains no `pip install`, and has no `--index-url`/`UV_INDEX*` value matching `cu\d{2,3}|cuda|nvidia`.
  - Planted cases, as in the old test: a Dockerfile string with `uv pip install -r requirements.txt`, and a fake lock dict with an `nvidia-cublas-cu12` package, each produce a problem. Expose `lock_problems(lock: dict) -> list[str]` and `dockerfile_problems(text: str) -> list[str]` so the planted cases call them directly.

- [ ] **Step 2: Run it and confirm it fails**

  Run `cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_cpu_torch_lock.py -q` (old venv, still present).
  Expected: FAIL. `uv.lock` is missing, and the Dockerfile uses `uv pip install`.

- [ ] **Step 3: Create the workspace**

  - **`backend/pyproject.toml`** (virtual root, no `[project]`):
    - `[tool.uv.workspace] members = ["django_app", "fastapi_ai"]`
    - the `pytorch-cpu` index and the two marker-scoped sources from Global Constraints
  - **Each member's `pyproject.toml`:**
    - `[project]` with `name`, `version = "0.0.0"`, `requires-python = ">=3.12,<3.13"`, and `dependencies` copied line for line from its `requirements.txt`, with the inline comments kept as TOML comments. The `lightgbm` and `requests` comments in fastapi are the ones that matter.
    - Django changes `Django>=5.0` to `Django~=5.2`.
    - `[dependency-groups] dev = ["pytest>=8"]`; fastapi's `dev` also has `"pyyaml>=6"`, because `tests/test_litellm_config.py` imports yaml.
    - fastapi has `eval = ["deepeval>=1.1.4", "ragas>=0.1.21", "datasets>=2.20.0"]`.
    - Members are not installable packages: use uv's setting for that (`[tool.uv] package = false`). Confirm `uv sync --package <name>` still works with it, and record the result in the task report.
  - Run `uv lock` in `backend/`. It must resolve as one lock. If two members conflict, report the conflict instead of splitting the lock.
  - Delete the four `requirements*.txt` files.

- [ ] **Step 4: Rewrite both Dockerfiles**

  Same base image, apt lines, uv copy and `CMD` as today. The new flow:
  1. `ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"`
  2. `WORKDIR /build`
  3. Copy `pyproject.toml`, `uv.lock`, `django_app/pyproject.toml` and `fastapi_ai/pyproject.toml` into place.
  4. `RUN uv sync --frozen --no-dev --no-cache --package <name> --no-install-workspace`
  5. `WORKDIR /app`
  6. `COPY <service>/ .`

- [ ] **Step 5: Create `backend/.dockerignore` and point the dev compose at it**

  - The ignore list: `**/.venv`, `**/__pycache__`, `**/.pytest_cache`, `**/.env`, `**/.env.*`, `!**/.env.example`, `litellm.env`, `**/media`, `**/private_media`, `contract_tests/`, `**/tests/`, `**/tmp/`, `**/.deepeval/`.
  - Do **not** exclude `**/models/` yet; Task 4 does that together with the mounts.
  - Add any other large local artifact you find, and list it in the report.
  - `docker-compose.yml`: `django_app.build` becomes `{context: ./backend, dockerfile: django_app/Dockerfile}`, and `fastapi_ai.build` likewise.

- [ ] **Step 6: Switch CI to the lock (`.github/workflows/ci.yml`)**

  - **New `lock` job:** `actions/checkout@v4`, `astral-sh/setup-uv@<exact tag>` with `version: "0.9.17"`, then `uv lock --check` with `working-directory: backend`.
  - **`django`, `fastapi`, `contract` jobs:**
    - Replace `setup-python` and the pip/uv-pip lines with `setup-uv` (same pin, `version: "0.9.17"`, `python-version: "3.12"`, `enable-cache: true`).
    - Install with:
      - `uv sync --frozen --package sanadi-django --group dev` (django job)
      - `--package sanadi-fastapi --group dev` (fastapi job)
      - `--all-packages --group dev` (contract job)
    - Then `echo "$GITHUB_WORKSPACE/backend/.venv/bin" >> "$GITHUB_PATH"`, so the existing `python manage.py ...` and `python -m pytest ...` steps run unchanged.
  - **New `images` job:**
    - `docker/setup-buildx-action@<exact tag>`
    - then `docker/build-push-action@<exact tag>` twice, with `context: backend`, `file: backend/<service>/Dockerfile`, `push: false`, `cache-from: type=gha,scope=<service>`, `cache-to: type=gha,mode=max,scope=<service>`.

- [ ] **Step 7: Switch local tooling and docs to `backend/.venv`**

  - **`start_backends_local.bat`:** replace the venv creation and install with `uv sync --all-packages --group dev` run in `backend`. Set `PY=%ROOT%\backend\.venv\Scripts\python.exe`.
  - **`Makefile`:** `test` and `contract` use `../.venv/Scripts/python.exe` paths relative to their `cd`. Exact paths:
    - `backend/django_app` → `../.venv/Scripts/python.exe`
    - `backend/fastapi_ai` → `../.venv/Scripts/python.exe`
    - `backend` → `.venv/Scripts/python.exe`
  - **`README.md` (lines 142 onwards) and `backend/README.md`:** describe `uv sync`, the venv location, and the upgrade policy (`uv lock --upgrade` or `--upgrade-package X`, review the lock diff, let CI test it).
  - **The two evaluation READMEs and `llm_judge.py`:** use `uv sync --package sanadi-fastapi --group eval`.
  - **`clear_patient_memory_qdrant.py`:** the message points at `backend/fastapi_ai/pyproject.toml`.
  - **`AGENTS.md`:** update the commands table and the CPU-torch rule. The rule now reads "torch is locked from the PyTorch CPU index for Linux in `backend/uv.lock`; `test_cpu_torch_lock.py` guards it".

- [ ] **Step 8: Sync and run every suite from the new venv**

  - In `backend`: `uv sync --all-packages --group dev`.
  - Run each suite (Docker Desktop up; contract uses the throwaway database):
    - `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q`. Expected: all pass, including `test_cpu_torch_lock.py`.
    - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test`. Expected: OK.
    - `make contract`. Expected: all pass.
  - Run `git grep -n -E "requirements(-eval)?\.txt|\.venv/Scripts|/\.venv\b" -- . ':!docs/superpowers' ':!.superpowers'`. Expected: only `backend/.venv` paths, never a repo-root `.venv`.

- [ ] **Step 9: Prove the dependency layer is cached on code-only changes**

  - Run `docker compose build fastapi_ai` twice. Between the runs, append a blank line to `backend/fastapi_ai/main.py`, then revert it after.
  - Expected: the second build shows the `uv sync` step as `CACHED`.
  - Then: `docker run --rm sanadi-fastapi_ai:latest python -c "import torch; print(torch.version.cuda)"`. Expected: `None`.

- [ ] **Step 10: Prove lock drift fails**

  Temporarily add `"rapidfuzz>=3.9.1"` (any change) to the fastapi `pyproject.toml`, then run `uv lock --check` in `backend`. Expected: non-zero exit. Revert the change.

- [ ] **Step 11: Commit**

```bash
git add -A backend/pyproject.toml backend/uv.lock backend/.dockerignore backend/django_app backend/fastapi_ai docker-compose.yml .github/workflows/ci.yml scripts/start_backends_local.bat Makefile README.md backend/README.md AGENTS.md
git commit -m "build: lock both services in one uv workspace and install from the lock everywhere"
```

  Check `git status` first, so the owner's uncommitted `.example` file moves are not swept in.

---

### Task 2: PyJWT replaces python-jose

**Files:**
- Modify: `backend/django_app/documents/services/pipeline.py:15,216`, `backend/fastapi_ai/core/security.py:4-21`, `backend/django_app/documents/tests/test_service_token.py`, `backend/fastapi_ai/tests/test_extraction_size_limit.py:3`, both member `pyproject.toml` files, `backend/uv.lock`
- Create: `backend/contract_tests/test_jwt_compat.py`

**Interfaces:**
- Consumes:
  - `_get_service_token(user_id: int) -> str` (Django, unchanged signature and payload)
  - `decode_access_token(token: str) -> dict` (FastAPI, unchanged signature; raises `HTTPException(401, "Invalid or expired token")`)
- Produces: nothing new.

- [ ] **Step 1: Write the failing contract test `backend/contract_tests/test_jwt_compat.py`**

  It uses the existing conftest, so Django is set up and both apps are on `sys.path`.
  - `test_django_service_token_verifies_in_fastapi`:
    - Set `settings.SIMPLE_JWT["SIGNING_KEY"]` and FastAPI's `settings.jwt_shared_secret` to the same value with monkeypatch.
    - `decode_access_token(_get_service_token(7))["user_id"] == 7`.
  - `test_simplejwt_access_token_verifies_in_fastapi`: `str(AccessToken.for_user(<unsaved User with id=5>))` decodes, and `["user_id"]` equals `5` (compare as `int(...)`, because simplejwt may stringify it).
  - `test_tampered_and_expired_tokens_are_401`: a token with the last character changed, and one with `exp` in the past (signed with PyJWT), each raise `HTTPException` with `status_code == 401`.
  - The test module imports `jwt` (PyJWT), never `jose`.

- [ ] **Step 2: Run it and confirm the import fails**

  Run `make contract`. Expected: an `ImportError` or collection error, because PyJWT is not declared and `jose` is still in use.

- [ ] **Step 3: Swap the libraries**

  - `uv remove --package sanadi-django python-jose` and `uv add --package sanadi-django "PyJWT>=2.8"`; the same for `sanadi-fastapi`.
  - `pipeline.py`: `import jwt`. The `jwt.encode(...)` call is unchanged.
  - `security.py`: `import jwt`, `jwt.decode(token, settings.jwt_shared_secret, algorithms=[settings.jwt_algorithm])`, catching `jwt.PyJWTError`.
  - The two existing tests switch to `jwt` and `jwt.PyJWTError` (`InvalidSignatureError` is a subclass).

- [ ] **Step 4: Run the suites**

  `make contract`, the Django suite and the FastAPI suite, as in Task 1 Step 8. Expected: all pass. `git grep -n "jose" -- backend` returns nothing.

- [ ] **Step 5: Commit** (`backend/` paths only)

  Message: `refactor: use PyJWT in both services instead of python-jose; prove token compatibility`.

---

### Task 3: Django is pooler-safe, serves its static files, and has `/healthz`

**Files:**
- Modify: `backend/django_app/core/settings.py` (`DATABASES` block at lines 81-86, `MIDDLEWARE` at line 52, static settings at line 93), `backend/django_app/core/urls.py`, `backend/django_app/Dockerfile`, `backend/django_app/pyproject.toml`, `backend/uv.lock`, `backend/.env.example`, `.gitignore`
- Create: `backend/django_app/core/health.py`, `backend/django_app/core/test_health.py`

**Interfaces:**
- Produces:
  - `GET /healthz` returns 200 with `{"status": "ok"}`, or 503 with `{"status": "db_unreachable"}`. Task 4's healthcheck and Task 5's deploy script call it.
  - `STATIC_ROOT = BASE_DIR / "staticfiles"`.

- [ ] **Step 1: Write the failing tests in `core/test_health.py`** (Django `TestCase`, like `core/test_register.py`)

  - `test_healthz_ok`: `self.client.get("/healthz")` gives status 200 and JSON `{"status": "ok"}`.
  - `test_healthz_reports_unreachable_db`: patch `core.health.connection.cursor` to raise `OperationalError`; the response is 503 with `{"status": "db_unreachable"}`.
  - `test_database_settings_are_pooler_safe`:
    - `settings.DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] is True`
    - `settings.DATABASES["default"]["OPTIONS"]["prepare_threshold"] is None`
  - `test_whitenoise_follows_security_middleware`: `MIDDLEWARE[1] == "whitenoise.middleware.WhiteNoiseMiddleware"` and `MIDDLEWARE[0]` is the security middleware.

- [ ] **Step 2: Run the tests and confirm they fail**

  Run `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test core.test_health`. Expected: 4 failures or errors.

- [ ] **Step 3: Implement**

  - `uv add --package sanadi-django "whitenoise>=6.7"`.
  - `health.py`: a plain Django view `healthz(request) -> JsonResponse` that runs `SELECT 1` through `django.db.connection`. Route it at `path("healthz", healthz)`, with no trailing slash, matching FastAPI's `/health`.
  - `settings.py`:
    - insert the WhiteNoise middleware at index 1
    - `STATIC_ROOT = BASE_DIR / "staticfiles"`
    - `STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}, "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}}`
    - after the `dj_database_url.parse(...)` call, set `DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True` and `DATABASES["default"].setdefault("OPTIONS", {})["prepare_threshold"] = None`
    - one comment line explaining why: the Supabase transaction pooler cannot keep prepared statements or server-side cursors
  - `Dockerfile`: after `COPY django_app/ .`, add `RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput`. Settings must import without a database; verify it.
  - `.gitignore`: add `backend/django_app/staticfiles/`.
  - `backend/.env.example`: under `DATABASE_URL`, add commented lines for the Supabase transaction pooler format, `postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require`, and a note that the session pooler (port 5432) is too small for Django plus FastAPI.

- [ ] **Step 4: Run the tests**

  Run the full Django suite and `make contract`. Expected: OK, which shows the new database options are harmless on local Postgres. Then build the Django image (`docker compose build django_app`). Expected: `collectstatic` succeeds during the build.

- [ ] **Step 5: Commit**

  Message: `feat(django): /healthz, WhiteNoise static files, Supabase-pooler-safe database options`.

---

### Task 4: Weights mounted instead of baked, and the demo compose file

**Files:**
- Rename: `docker-compose.prod.yml` → `docker-compose.demo.yml`
- Modify: `docker-compose.demo.yml`, `docker-compose.yml`, `backend/.dockerignore`, `.gitignore`, `AGENTS.md` (weights rule)
- Create: `backend/.env.demo.example`

**Interfaces:**
- Consumes: `/healthz` (Task 3), and the image layout from Task 1.
- Produces:
  - the demo compose services `caddy`, `litellm`, `migrate`, `django_app`, `fastapi_ai`
  - images `sanadi-django:${SANADI_SHA}` and `sanadi-fastapi:${SANADI_SHA}`
  - weight mounts `./models/{clinic,screening,nutrition}` → `/app/{...}/models`
  - Task 5's script runs `docker compose -f docker-compose.demo.yml build | run --rm migrate | up -d --wait --wait-timeout 900`.

- [ ] **Step 1: Stop baking weights**

  - Add `**/models/` to `backend/.dockerignore`.
  - In `docker-compose.yml`, mount `./backend/fastapi_ai/clinic/models:/app/clinic/models:ro`, and likewise for `screening` and `nutrition`, on `fastapi_ai`.
  - Update the `AGENTS.md` weights rule: "never baked into images; dev and demo compose mount them".

- [ ] **Step 2: Write `docker-compose.demo.yml`** (from the renamed file)

  - `caddy` and `litellm` stay as they are. `caddy.depends_on` gets `django_app` and `fastapi_ai`, both with `condition: service_healthy`.
  - `django_app`:
    - `build: {context: ./backend, dockerfile: django_app/Dockerfile}`
    - `image: sanadi-django:${SANADI_SHA:?set SANADI_SHA to the commit being deployed}`
    - `depends_on: {migrate: {condition: service_completed_successfully}}`
    - healthcheck: `["CMD", "curl", "-fsS", "http://localhost:8000/healthz"]`, interval 10s, timeout 5s, retries 6, start_period 60s
    - the `ghcr.io/...` line is removed
  - `migrate`:
    - `image: sanadi-django:${SANADI_SHA:?...}`, `pull_policy: never`
    - the same `env_file`/`environment` as `django_app`
    - `command: ["python", "manage.py", "migrate", "--noinput"]`, `restart: "no"`
  - `fastapi_ai`:
    - `build: {context: ./backend, dockerfile: fastapi_ai/Dockerfile}`
    - `image: sanadi-fastapi:${SANADI_SHA:?...}`
    - volumes `./models/screening`, `./models/clinic` and `./models/nutrition` → `/app/<svc>/models:ro`
    - healthcheck: `["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8001/health', timeout=5)"]`, interval 15s, timeout 10s, retries 10, start_period 600s
  - Keep the existing `env_file` and `environment` keys and the volumes section.

- [ ] **Step 3: Create `backend/.env.demo.example` and ignore the real file**

  - Same keys as `backend/.env.example`, with demo values as placeholders:
    - `DATABASE_URL` in the transaction-pooler format from Task 3
    - `DJANGO_DEBUG=false`
    - `FRONTEND_ORIGINS=https://<your-app>.vercel.app`
    - `AI_SERVICE_URL=http://fastapi_ai:8001` and `FASTAPI_BASE_URL=http://fastapi_ai:8001`
  - A header comment: `deploy/push-env.sh` uploads your `backend/.env.demo` to the VM as `~/sanadi/backend/.env`.
  - `.gitignore`: add `backend/.env.demo`.

- [ ] **Step 4: Validate**

  - `SANADI_SHA=test docker compose -f docker-compose.demo.yml config --quiet`. Expected: exit 0. Run it with dummy `backend/.env` and `backend/litellm.env` only if they are missing; create those in the scratchpad and pass `--env-file` only if compose demands it. Never read the real ones.
  - Without `SANADI_SHA`: expected non-zero with the `set SANADI_SHA` message.
  - `docker compose build fastapi_ai`, then `docker compose up -d --wait fastapi_ai` (dev compose, dev database untouched; FastAPI does not migrate). Then `curl -fsS localhost:8001/health`. Expected: 200 with the weights read from the mounts. Then `docker compose stop fastapi_ai`.
  - Report the new image size against the 4.53 GB baseline.

- [ ] **Step 5: Commit**

  Message: `build: mount model weights instead of baking them; demo compose with migrate step and healthchecks`. Use `git mv` for the rename.

---

### Task 5: VM scripts (`remote-deploy.sh` and the one-time bootstrap)

**Files:**
- Create: `deploy/remote-deploy.sh`, `deploy/push-env.sh`, `deploy/sync-models.sh`, `deploy/setup-github-oidc.sh`, `deploy/README.md`, `deploy/tests/remote_deploy_args_test.sh`
- Modify: `deploy/1-provision-vm.sh`, `deploy/2-setup-vm.sh`, `.github/workflows/ci.yml` (new `deploy` job)
- Delete: `deploy/3-start.sh`, `deploy/4-stop-vm.sh`

**Interfaces:**
- Consumes: the demo compose from Task 4, and `/healthz` and `/health`.
- Produces:
  - `deploy/remote-deploy.sh <40-hex-sha>`, run on the VM from `~/sanadi`. Exit codes: 0 deployed; 2 bad argument; 3 dirty checkout; 4 migrate failed (old stack still running); 5 unhealthy after start.
  - the secret names Task 6 reads: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `DEMO_HOST`, `DEMO_SSH_KEY`, `DEMO_SSH_KNOWN_HOSTS`

- [ ] **Step 1: Write the failing argument test `deploy/tests/remote_deploy_args_test.sh`**

  It runs the script in a temporary directory that is **not** a git checkout, so any git call would fail differently. It asserts that each of these exits `2` and prints `not a full commit SHA` on stderr:
  - no argument
  - `main`
  - `89cc964` (short SHA)
  - `$(printf 'a%.0s' {1..40});id` (injection)
  - a 40-character string containing `g`
  - an uppercase 40-hex string

  It prints `PASS` and exits 0 when all six hold.

- [ ] **Step 2: Run it and confirm it fails**

  Run `bash deploy/tests/remote_deploy_args_test.sh`. Expected: FAIL, because the script does not exist.

- [ ] **Step 3: Write `deploy/remote-deploy.sh`** (`set -euo pipefail`)

  The behaviour is spec section 6, steps 1–8, with these decisions:
  - Validate `^[0-9a-f]{40}$` first, before any other command; exit 2 otherwise.
  - Re-exec guard: after `git -C ~/sanadi checkout --detach "$SHA"`, run `exec env SANADI_REEXEC=1 bash ~/sanadi/deploy/remote-deploy.sh "$SHA"`. The fetch/checkout block is skipped when `SANADI_REEXEC=1`.
  - If `git status --porcelain` is dirty, exit 3.
  - `docker compose -f docker-compose.demo.yml run --rm migrate` failing exits 4, with the Supabase-paused hint.
  - `up -d --wait --wait-timeout 900`, then `curl -fsS --retry 10 --retry-delay 6 --retry-all-errors` against `https://sanadi.duckdns.org/health` and `/healthz`. The domain is a variable `DEMO_DOMAIN` defaulting to `sanadi.duckdns.org`. On failure, print `docker compose logs --tail 50 <svc>` per service and exit 5.
  - Prune: remove the `sanadi-django` and `sanadi-fastapi` tags that are not among the 3 newest by creation time.

- [ ] **Step 4: Write the bootstrap scripts and docs**

  - `1-provision-vm.sh`: open ports 80 (priority 1001) and 443 (priority 1002) instead of 8000.
  - `2-setup-vm.sh`:
    - install Docker (as today)
    - `ssh-keygen -t ed25519 -N "" -f ~/.ssh/sanadi_repo`, print the public key with "add it as a read-only deploy key on GitHub", wait for Enter
    - clone `git@github.com:yessine-hakim/Sanadi.git ~/sanadi` with `GIT_SSH_COMMAND` using that key, and persist it with `git -C ~/sanadi config core.sshCommand`
    - append a public key passed as `$1` (the workflow key) to `~/.ssh/authorized_keys`
    - the GHCR login is removed
  - `push-env.sh <host>`: `scp` `backend/.env.demo` → `~/sanadi/backend/.env`, `backend/litellm.env` → `~/sanadi/backend/litellm.env`, `litellm_config.yaml` → `~/sanadi/litellm_config.yaml`. Fail with a clear message if a local file is missing. Never `cat` them.
  - `sync-models.sh <host>`: `rsync -az --delete` each `backend/fastapi_ai/<svc>/models/` → `~/sanadi/models/<svc>/`, for clinic, screening and nutrition.
  - `setup-github-oidc.sh`:
    - `az ad app create --display-name sanadi-github-demo`, then `az ad sp create`
    - `az ad app federated-credential create` with subject `repo:yessine-hakim/Sanadi:ref:refs/heads/main` and issuer `https://token.actions.githubusercontent.com`, audience `api://AzureADTokenExchange`
    - `az role assignment create --role "Virtual Machine Contributor" --scope <sanadi-rg id>`
    - generate the workflow SSH key pair, and `ssh-keyscan` the VM for `DEMO_SSH_KNOWN_HOSTS`
    - `gh secret set` for the six names; the private key is piped, never echoed
    - print the workflow public key for `2-setup-vm.sh`
  - `deploy/README.md`: the one-time order (provision → DuckDNS → OIDC setup → VM setup → push-env → sync-models → Supabase project → Vercel), the "dispatch from `main`" rule, demo up and down, rollback, and the Supabase 7-day pause.
  - Delete `3-start.sh` and `4-stop-vm.sh`.

- [ ] **Step 5: Add the CI `deploy` job and run it locally**

  - CI job: `actions/checkout@v4`, then `docker run --rm -v "$PWD:/mnt" -w /mnt koalaman/shellcheck:<exact tag ≥2 weeks old> deploy/*.sh deploy/tests/*.sh`, then `bash deploy/tests/remote_deploy_args_test.sh`.
  - Locally: run the same shellcheck command through Docker, and the test with Git Bash. Expected: shellcheck clean, and the test prints `PASS`.

- [ ] **Step 6: Commit**

  Message: `feat(deploy): versioned remote deploy script and one-time VM/OIDC bootstrap; drop manual start/stop scripts`.

---

### Task 6: The demo workflow

**Files:**
- Create: `.github/workflows/demo.yml`
- Modify: `.github/workflows/ci.yml` (`deploy` job gains actionlint), `README.md` (deployment section), `AGENTS.md` (Commands and Workflow sections), `docs/superpowers/specs/2026-10-14-platform-upgrade-roadmap.md` (mark phase 1 implemented, one line)

**Interfaces:**
- Consumes: the secret names and `remote-deploy.sh` exit codes from Task 5, and the `CI` workflow name from `ci.yml`.
- Produces: the workflow `Demo`, with inputs `action`, `ref` and `force`.

- [ ] **Step 1: Write `demo.yml`**

  - Triggers, inputs, concurrency and permissions as in spec section 6.
  - Job `up` (when `inputs.action == 'up'`) and job `down` (otherwise).
  - **`up` steps:**
    1. `actions/checkout@v4` with `fetch-depth: 0`.
    2. A resolve step:
       - `SHA=$(git rev-parse --verify "${REF}^{commit}")`, with `REF` passed through `env:` from `inputs.ref`. Never interpolate `${{ inputs.ref }}` inside `run:`.
       - Then `[[ $SHA =~ ^[0-9a-f]{40}$ ]]`, and write it to `$GITHUB_OUTPUT`.
    3. A CI gate (skipped when `inputs.force`):
       - `gh run list --workflow CI --commit "$SHA" --json conclusion,status --limit 1`
       - fail unless `status == "completed"` and `conclusion == "success"`, with the message `CI is not green for $SHA; rerun with force to override`.
    4. `azure/login@<exact tag>` with the three `AZURE_*` secrets.
    5. `az vm start -g sanadi-rg -n sanadi-vm`.
    6. Write the SSH key and known hosts to `~/.ssh` (mode 600). Wait for SSH with a loop of 30 tries, 10 s apart, using `ssh -o BatchMode=yes -o ConnectTimeout=5 azureuser@"$DEMO_HOST" true`.
    7. `ssh azureuser@"$DEMO_HOST" "bash ~/sanadi/deploy/remote-deploy.sh $SHA"`.
    8. Write the URL `https://sanadi.duckdns.org`, the SHA and `git log -1 --format=%s "$SHA"` to `$GITHUB_STEP_SUMMARY`.
  - **`down` steps:** `azure/login`, then `az vm deallocate -g sanadi-rg -n sanadi-vm`.

- [ ] **Step 2: Lint it**

  - Add an actionlint step to the CI `deploy` job: `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:<exact tag ≥2 weeks old>`.
  - Run the same command locally. Expected: no findings for `ci.yml` or `demo.yml`.
  - Run `git grep -n '\${{ inputs.ref }}' .github/workflows/demo.yml`. Expected: it appears only in `env:`, never in `run:`.

- [ ] **Step 3: Docs**

  - `README.md`: a short "Demo deployment" section pointing at `deploy/README.md` and the Actions tab.
  - `AGENTS.md`: add "Demo: Actions → Demo (dispatch from `main`), up/down; rollback = up with an older ref" to the Commands section, and the `docker-compose.demo.yml` name.
  - Roadmap: append "(implemented: see plan 2026-10-14-reproducible-builds-and-demo-cd)" to the phase 1 rows.

- [ ] **Step 4: Commit**

  Message: `feat(ci): one-click Demo workflow (up/down) gated on green CI, with actionlint`.

- [ ] **Step 5: Owner acceptance** (not runnable by an agent)

  The owner runs the `deploy/README.md` bootstrap once, then Demo up from `main`, then Demo down. Expected:
  - the run summary shows the URL and SHA
  - `https://sanadi.duckdns.org/healthz` returned 200 during the run
  - the VM ends deallocated
