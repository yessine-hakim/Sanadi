# Reproducible builds and one-click demo deploys

Date: 2026-10-14 · Status: draft for review
Phase **1** of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md).

## Goal

What CI tests is exactly what runs in a demo, dependency upgrades are deliberate, and a demo goes from a stopped VM to a live HTTPS URL with one click.

Sanadi is a demo and portfolio project, not a production service. The bar is "starts quickly, cheap, never breaks on demo day", not production-grade operations.

**Success criteria**
- Every Python dependency of both services is pinned in one lockfile, `backend/uv.lock`. Local dev, CI and the Docker images all install from it with `--frozen`. CI fails when a `pyproject.toml` changes without the lock.
- Docker and CI install CPU-only torch from the lock. Windows dev installs keep PyPI's torch.
- Django is pinned to 5.2 LTS. `python-jose` is gone; both services use PyJWT.
- No model weights are baked into images. Dev and demo both mount them from disk, including the nutrition weights.
- A "Demo up" run of a green commit starts the VM, builds that commit, migrates Supabase, starts the stack, and finishes only when `https://sanadi.duckdns.org/health` and `/healthz` answer. "Demo down" deallocates the VM.
- Rollback = "Demo up" with an older commit.
- CI builds both Docker images on every PR.

## Decisions (from the owner)

- **Lockfiles:** one uv workspace for both services (approach A). Rejected: two separate lockfiles, which can disagree on shared libraries and break the single local venv; and `uv pip compile` requirements files, which are per-platform and awkward for the CPU torch index.
- **Database:** Supabase (free tier), through the transaction pooler.
- **Hosting:** the existing Azure VM (`Standard_B4ms`, `sanadi-rg/sanadi-vm`), started only for demos, running Docker Compose behind Caddy. The frontend is on Vercel. Rejected: managed containers (a 4.5 GB torch image needs paid 4–8 GB tiers, and slow cold starts are bad for live demos); putting the frontend on the VM too (loses Vercel's free hosting and preview URLs).
- **Images:** built on the VM, with no registry. The repo is private, and GitHub Free's roughly 500 MB private package storage cannot hold the 4.5 GB FastAPI image. Rejected: Azure Container Registry (cost and a separate weights source) and public GHCR images (would expose code and trained models).
- **VM lifecycle:** the workflow starts and deallocates the VM through Azure OIDC.

## Scope

**In:**
1. uv workspace and lockfile
2. PyJWT and the Django pin
3. image and compose changes
4. Supabase connection settings
5. Django static files and health endpoint
6. the demo workflow and the VM bootstrap scripts
7. CI changes
8. docs (`README.md`, `backend/README.md`, `AGENTS.md`, `Makefile`, `scripts/start_backends_local.bat`)

**Out:**
- Observability (phase 2).
- Celery and Redis, and lowering the gunicorn 600 s timeout (phase 3).
- Asymmetric JWT (phase 5). The Django service token keeps HS256 and its claims, including the hard-coded `role: "patient"` "elevation" in `documents/services/pipeline.py:_get_service_token`, which phase 5 should revisit.
- Media on Azure Blob (skipped by the owner).
- Automating Vercel or Supabase setup. Both are one-time owner steps, documented.

## Design

### 1. uv workspace and lockfile

- `backend/pyproject.toml` is the workspace root.
  - It declares the members `django_app` and `fastapi_ai`.
  - It has a `dev` dependency group holding `pytest`, and any test-only tools the suites already use.
  - It holds the PyTorch CPU index, `[[tool.uv.index]] name = "pytorch-cpu"` with `url = "https://download.pytorch.org/whl/cpu"`, `explicit = true`.
  - It sets `[tool.uv.sources]` for `torch` and `torchvision` to that index with `marker = "sys_platform == 'linux'"`. Linux (Docker, CI) locks the CPU wheels; Windows locks PyPI's.
- `backend/django_app/pyproject.toml` (project `sanadi-django`) and `backend/fastapi_ai/pyproject.toml` (project `sanadi-fastapi`) carry today's `requirements.txt` contents, including the explanatory comments (for example why `lightgbm` stays).
  - Both are applications, not installable packages. The implementer confirms the uv setting that makes a member non-installable while keeping `uv sync --package <name>` working, and records it.
  - `requires-python = ">=3.12,<3.13"`, matching the images and CI.
- `backend/uv.lock` is committed.
- `backend/requirements.txt`, `backend/django_app/requirements.txt` and `backend/fastapi_ai/requirements.txt` are deleted. Nothing may reference them afterwards (grep check).
- The local venv moves from `<repo>/.venv` to `backend/.venv`, uv's workspace default. `scripts/start_backends_local.bat`, the `Makefile` (`test`, `contract`), `README.md`, `backend/README.md` and `AGENTS.md` are updated:
  - `uv sync --all-packages` creates and updates it.
  - Commands run through `uv run` or the new venv path.
- Upgrade policy, documented in `backend/README.md`: run `uv lock --upgrade` (or `--upgrade-package X`), review the lock diff, and let CI test it.

### 2. PyJWT and the Django pin

- Django: `Django~=5.2`. `python-jose` is removed from both services; `PyJWT` is added to both.
  - Django already gets PyJWT through `djangorestframework-simplejwt`, but declares it directly because it imports it.
- `documents/services/pipeline.py:_get_service_token` signs with `jwt.encode(payload, secret, algorithm="HS256")` from PyJWT. The payload is unchanged.
- `fastapi_ai/core/security.py:decode_access_token` decodes with PyJWT and catches `jwt.PyJWTError` (which covers expiry) in place of `jose.JWTError`.
  - The same algorithm allowlist from settings.
  - The same 401 response.
- **Test (contract tests):** a token from Django's `_get_service_token`, and a token from simplejwt's `AccessToken`, both decode with FastAPI's `decode_access_token`. An expired or tampered token raises the 401. It lives in `backend/contract_tests/` because it needs both services.
- `test_dockerfile_cpu_torch.py` is rewritten for the new mechanism:
  - It asserts that the lock resolves `torch` for Linux from the `pytorch-cpu` index, with no `+cu` local version and no `nvidia-*` package in the Linux resolution.
  - It asserts that the FastAPI Dockerfile installs with `uv sync --frozen`.

### 3. Images and compose

- **Build context** for both images is `backend/`, with `dockerfile: django_app/Dockerfile` and `dockerfile: fastapi_ai/Dockerfile`.
- New `backend/.dockerignore`:
  - `**/.venv`, `**/__pycache__`, `**/.pytest_cache`
  - `**/.env`, `litellm.env`
  - `**/media`, `**/private_media`
  - `**/models/`
  - `contract_tests/`, `**/tests/`
  - any other local artifacts the implementer finds (list them)
  - The other service's directory is not excluded, because both members must be visible to uv. Its files are simply not copied by that Dockerfile.
- **Dockerfiles** (same base, `python:3.12-slim`, and uv `0.9.17`):
  1. Copy `pyproject.toml`, `uv.lock` and both members' `pyproject.toml`.
  2. `uv sync --frozen --no-dev --package <name> --no-install-workspace`, so this layer is cached across code changes.
  3. Copy only that service's source.
  4. Put the venv on `PATH`.
  - Commands stay as today: gunicorn gthread 2×8 with `--timeout 600`, and uvicorn single process.
  - The Django image runs `collectstatic --noinput` at build time.
- **Weights are never baked in** (they are excluded from the context).
  - Dev `docker-compose.yml` mounts `./backend/fastapi_ai/{clinic,screening,nutrition}/models` into `/app/<svc>/models`.
  - Demo compose mounts `./models/{clinic,screening,nutrition}`. Today's production compose lacks the nutrition mount, so the nutrition YOLO model would be missing; that is fixed.
- **`docker-compose.prod.yml` is renamed `docker-compose.demo.yml`.**
  - `django_app` and `fastapi_ai` get a `build:` section, and an `image: sanadi-<svc>:${SANADI_SHA:?}` tag.
  - The `ghcr.io/edamhakim/...` image references are removed.
  - A one-shot `migrate` service, from the Django image with the same env, runs `python manage.py migrate --noinput`. `django_app` depends on it with `condition: service_completed_successfully`.
  - Healthchecks: `fastapi_ai` uses `/health`, `django_app` uses `/healthz`. Caddy depends on both being healthy.
- **Caddyfile:** no change. Its catch-all `handle` already sends `/healthz` to Django.

### 4. Supabase connection

- Use the **transaction pooler** (Supavisor, port 6543). It allows many more clients than the free tier's session pool (about 15; Django up to 16 plus FastAPI up to 16 would exceed it) and works over IPv4. Supabase's direct connection is IPv6-only, while the Azure VM is IPv4.
- **Django `DATABASES`:**
  - `DISABLE_SERVER_SIDE_CURSORS = True`.
  - `OPTIONS["prepare_threshold"] = None`, so psycopg 3 never prepares statements, which transaction pooling breaks.
  - Both are harmless on the local Postgres, so there is one configuration everywhere.
  - `conn_max_age=600` stays.
- **FastAPI:** already uses `prepare_threshold=None`; no change.
- The `DATABASE_URL` in the VM's `backend/.env` carries `sslmode=require`. `backend/.env.example` documents the Supabase URL format with a placeholder.
- **Contract tests:** the existing suites run against local Postgres with the new Django options, which proves they are harmless there.

### 5. Django static files and health

- Add `whitenoise`. Add its middleware right after `SecurityMiddleware`, set `STATIC_ROOT = BASE_DIR / "staticfiles"`, and use compressed manifest storage. The admin (needed for doctor verification) is then styled with `DEBUG` off.
- `/healthz`: a plain Django view (not DRF, so no auth or throttling applies) returning `{"status": "ok"}` after a `SELECT 1`, so it proves the database is reachable.
- **Test:** `/healthz` returns 200 with the test database.

### 6. Demo workflow and VM bootstrap

**`.github/workflows/demo.yml`**
- Trigger: `workflow_dispatch`.
- Inputs:
  - `action`: `up` or `down`, default `up`.
  - `ref`: branch, tag or SHA, default `main`.
  - `force`: boolean, default false, which skips the CI gate.
- `concurrency: demo`, with `cancel-in-progress: false`.
- `permissions: id-token: write, contents: read, checks: read`.

**up:**
1. Resolve `ref` to a full SHA.
2. Unless `force`, require the `CI` workflow's run for that SHA to have concluded `success` (via `gh api`). Otherwise fail with a message naming the SHA.
3. `azure/login` with OIDC, using the repository secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID`. Then `az vm start -g sanadi-rg -n sanadi-vm`. This is a no-op if the VM is already running.
4. Write `DEMO_SSH_KEY` and `DEMO_SSH_KNOWN_HOSTS` (both secrets) to `~/.ssh`. Use strict host-key checking, and retry SSH until the VM answers, with a bounded wait.
5. `ssh azureuser@<DEMO_HOST> 'bash ~/sanadi/deploy/remote-deploy.sh <sha>'`. `DEMO_HOST` is a secret, the DuckDNS name or the static IP.
6. Write the URL, the SHA and the commit subject to `$GITHUB_STEP_SUMMARY`.

**down:** `azure/login`, then `az vm deallocate -g sanadi-rg -n sanadi-vm`.

**`deploy/remote-deploy.sh <sha>`** runs on the VM, with `set -euo pipefail`:
1. In `~/sanadi`: `git fetch --prune origin`, then `git checkout --detach <sha>`. Refuse if the working tree is dirty.
2. `export SANADI_SHA=<sha>`.
3. `docker compose -f docker-compose.demo.yml build`.
4. `docker compose -f docker-compose.demo.yml run --rm migrate`. On failure, exit non-zero before restarting anything; the old containers keep running.
5. `docker compose -f docker-compose.demo.yml up -d --wait`, bounded by a timeout.
6. Check `https://sanadi.duckdns.org/health` and `/healthz` with `curl` and retries.
7. On any failure, print the last 50 log lines per service (never `env`) and say: "if the database is unreachable, the Supabase free project may be paused: restore it from the dashboard".
8. Prune `sanadi-*` images, keeping the 3 most recent SHAs.

The script lives in the repo, so the deploy logic is versioned with the code it deploys. The workflow invokes whatever copy is on the VM. Step 1 checks out the target SHA, and the script then re-executes the freshly checked-out copy for steps 2–8, so the deploy logic always matches the commit being deployed.

**One-time bootstrap**, documented in `deploy/README.md` in order:
- **`1-provision-vm.sh`:** as today (Standard SKU public IP, which is static), but it opens ports 80 and 443 instead of 8000.
- **`2-setup-vm.sh`:**
  - installs Docker
  - creates an SSH key for a **read-only repo deploy key**, which the owner adds on GitHub, and clones the repo into `~/sanadi`
  - adds the workflow's public key to `authorized_keys`
  - The GHCR login is removed.
- **`push-env.sh <host>`:** `scp` the local `backend/.env.demo` to `~/sanadi/backend/.env`, `backend/litellm.env` to `~/sanadi/backend/litellm.env`, and `litellm_config.yaml` to `~/sanadi/litellm_config.yaml`. The workflow never sees app secrets. `backend/.env.demo` is added to `.gitignore`, because today's `.env` pattern does not match it. `backend/.env.demo.example` documents the Supabase URL, the CORS and CSRF origins (the Vercel domain), `DJANGO_DEBUG=false` and the allowed hosts.
- **`sync-models.sh <host>`:** `rsync` the three `models/` folders to `~/sanadi/models/<svc>`.
- **`setup-github-oidc.sh`:**
  - creates an Entra app registration and service principal
  - adds a federated credential for subject `repo:yessine-hakim/Sanadi:ref:refs/heads/main`
  - assigns the "Virtual Machine Contributor" role, scoped to `sanadi-rg`
  - stores `AZURE_*`, `DEMO_HOST`, `DEMO_SSH_KEY` and `DEMO_SSH_KNOWN_HOSTS` with `gh secret set`
  - The workflow must be dispatched from `main`, because the federated credential trusts only that branch. The `ref` input can still name any commit to deploy. This is documented.
- **Deleted:** `3-start.sh` (replaced by the workflow) and `4-stop-vm.sh` (replaced by "Demo down").
- **Owner one-time steps outside the repo:**
  - create the Supabase project and copy its transaction-pooler URL
  - connect Vercel to the repo with `BACKEND_URL` and `FASTAPI_URL` set to `https://sanadi.duckdns.org`
  - point DuckDNS at the VM's static IP
  - add the deploy key on GitHub

### 7. CI changes (`.github/workflows/ci.yml`)

- A `lock` job: `uv lock --check` in `backend/`.
- The `django`, `fastapi` and `contract` jobs install with uv: `astral-sh/setup-uv` pinned to an exact version, then `uv sync --frozen` for the needed packages and the dev group, then run the suites through `uv run`. The `pip install` and `uv pip install --torch-backend cpu` lines are removed. CPU torch now comes from the lock.
- An `images` job builds both images with `docker/build-push-action` (`push: false`, context `backend`, GitHub Actions cache), using the dev compose's Dockerfile paths.
- The `frontend` job is unchanged.

## Error handling

- A missing lock update fails CI.
- A red commit cannot be deployed without `force`.
- A migration failure stops the deploy before any restart.
- A health failure fails the run, with service logs in the output.
- An SSH or VM start timeout fails with a clear message.
- The deploy script refuses a dirty checkout on the VM.

## Testing

- CI: the lock check, frozen installs, both images built, and the existing suites (Django, FastAPI, contract, frontend).
- The new contract test for PyJWT token compatibility.
- The rewritten CPU-torch guard against the lock.
- The `/healthz` test.
- A grep check that nothing references `requirements.txt` or `python-jose` (`jose`) any more.
- Acceptance is the owner's first "Demo up" and "Demo down" against their Azure, Supabase, DuckDNS and Vercel accounts. It cannot run in CI.

## Risks

- A uv workspace needs both members to resolve together. Today's lists already share one local venv, so no conflict is expected, but the first `uv lock` may surface one; resolve it rather than splitting the lock.
- The torch platform marker means Windows and Linux torch differ by design. Tests run on Linux in CI.
- Building on the VM makes the first deploy slow (several minutes for the FastAPI image). Later deploys reuse cached layers.
- The Supabase free tier pauses after 7 days idle and has small limits. That is fine for demos, and documented.
- WhiteNoise and the `migrate` service are new moving parts. Both are standard and small.
- Moving the venv to `backend/.venv` breaks any personal shortcuts to `<repo>/.venv`. The old folder can be deleted by hand.
