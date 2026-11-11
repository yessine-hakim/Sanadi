# ⚙️ Sanadi Backend (Hybrid)

[![Django](https://img.shields.io/badge/django_app-Django-092e20)](https://www.djangoproject.com/)
[![FastAPI](https://img.shields.io/badge/fastapi_ai-FastAPI-009688)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/DB-PostgreSQL-4169e1)](https://www.postgresql.org/)

Hybrid stack: **`django_app`** (identity, RBAC, relational data) and **`fastapi_ai`** (AI inference and multimodal routes) share one **PostgreSQL** database. A Celery **worker** and **beat** (the Django image) run background jobs through a **Redis** broker; see [Background jobs](ARCHITECTURE.md#background-jobs).

**Related:** [README](../README.md) · [ARCHITECTURE.md](ARCHITECTURE.md)

---

## 🐳 Run with Docker

1. Set your database connection in **`backend/.env`** as `DATABASE_URL` (the default points at the Compose `db` service; run `docker compose up -d --wait db`).
2. Set up the JWT keys: from the repository root run `make jwt-keys`, paste the private part into `backend/jwt-private.env` (copy `backend/jwt-private.env.example`; only the Django containers read it) and the `JWT_PUBLIC_KEYS` line into `backend/.env`. The file is optional in the dev compose (`docker-compose.yml`) and for local runs: without it, and with `DJANGO_DEBUG=true`, Django signs with a throwaway key and FastAPI rejects every token with 401 until the `make jwt-keys` keys are set. The demo compose requires the file.
3. Set up the LLM proxy config first (compose fails without it): from the repository root run `cp backend/litellm_config.yaml.example backend/litellm_config.yaml` and `cp backend/litellm.env.example backend/litellm.env`, and edit both. Details in [LLM proxy](#-llm-proxy).
4. From the **repository root**:

```bash
docker compose up --build
```

This also starts `redis`, `worker` and `beat`. To start just those: `docker compose up -d --wait redis worker beat`.

---

## 🔀 LLM proxy

All model calls (made by FastAPI only) go through one **LiteLLM proxy** by alias (`sanadi-small`, `sanadi-large`, `sanadi-embedding`, `sanadi-transcribe`, `sanadi-tts`). Provider and deployment names live only in the proxy config.

1. From the repository root: `cp backend/litellm_config.yaml.example backend/litellm_config.yaml` (gitignored) and set your real provider/deployment names in it.
2. `cp backend/litellm.env.example backend/litellm.env` (gitignored) and fill in `LITELLM_MASTER_KEY` (must start with `sk-`) plus the provider keys the config reads (`AZURE_OPENAI_*` and `GEMINI_API_KEY`). Provider keys live only in this file, which is the only env file the proxy container sees. In **`backend/.env`** set `LLM_API_KEY` to the **same value** as `LITELLM_MASTER_KEY`.
3. Start it: `docker compose up -d litellm`. FastAPI reaches it at `LLM_BASE_URL` (`http://litellm:4000/v1` in Compose).
4. To swap provider, edit the `model:` line of the alias in `backend/litellm_config.yaml` and restart the `litellm` service. No application code or alias change is needed.
5. Spoken replies use `sanadi-tts` (`gemini/gemini-3.8-flash-tts`, same `GEMINI_API_KEY` as `sanadi-transcribe`). Set `LLM_MODEL_SPEECH` in `backend/.env` to change the alias; empty turns speech off. The free Gemini tier is for testing with made-up data only: it may use submitted content to improve Google's products and its quota is small. For real patients use a key from a billing-enabled Google Cloud project.

---

## 🌐 Local service URLs

| Service | URL |
|---------|-----|
| Django API | http://localhost:8000 |
| FastAPI AI | http://localhost:8001 |
| FastAPI OpenAPI | http://localhost:8001/docs |

---

## 🧪 Tests and contract checks

```bash
cd backend && uv sync --all-packages --group dev   # once; creates backend/.venv
cd backend/django_app && ../.venv/Scripts/python.exe manage.py test
cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q
make contract   # from the repo root
```

`make contract` needs **Docker Desktop running** (the `sanadi-db` container, `make db-up`). It creates the throwaway database `sanadi_contract`, migrates only that database, and runs `backend/contract_tests` (SQL schema contract and Django/FastAPI patient-access parity). The tests refuse to run on any database not named `*_contract`. On Windows, `make` needs a POSIX `sh` (Git Bash or WSL) as its shell, because the recipe sets `DATABASE_URL=...` inline; to run `backend/contract_tests` yourself, export `DATABASE_URL` first (a `.env` value is deliberately not a fallback). See [ARCHITECTURE.md](ARCHITECTURE.md#7-shared-database-contract-tests).

Notes: an exported environment variable beats the same key in `backend/.env`. torch is locked from the PyTorch **CPU** index for Linux in `uv.lock`, so the FastAPI image is CPU-only. Do not add uvicorn `--workers` (each worker loads every model); see the performance rules in ARCHITECTURE.md.

### Dependencies

Both services share one **uv workspace** in `backend/`: members `django_app` (`sanadi-django`) and `fastapi_ai` (`sanadi-fastapi`), one lock (`uv.lock`) and one venv (`backend/.venv`). Docker and CI install with `uv sync --frozen`, so the lock is what runs.

- Add or remove: `uv add --package sanadi-fastapi <dep>` / `uv remove ...`, run in `backend/`. Commit `uv.lock`.
- Offline evaluation packages (DeepEval, RAGAS): `uv sync --all-packages --group dev --group eval`.
- Upgrade policy: nothing upgrades by itself. Run `uv lock --upgrade` (or `--upgrade-package X`), review the `uv.lock` diff, and let CI test it.

---

## 📚 Further reading

- [ARCHITECTURE.md](ARCHITECTURE.md) — JWT contract, OCR pipeline, screening layout
- [../README.md](../README.md) — full install, `make`, and `scripts/start_backends_local.bat`

### Database image (pgvector)

The dev database (`make db-up`) and both CI Postgres services run `pgvector/pgvector:pg16`. A dev data volume created by the old `postgres:16-alpine` image may not start or may misbehave under this Debian-based image, for two reasons: file ownership differs (the postgres user is uid 70 on alpine, uid 999 on Debian) and glibc and musl collations differ. Before switching, dump the old database with `pg_dump` and restore it with `psql` into a fresh volume, or, if the dev data is disposable, remove the volume and let `make db-up` create a new database. Agents and CI never touch the dev database.

Supabase (the demo database) needs permission to create the `vector` extension. The Django migration creates it; if creation is refused, enable `vector` in the Supabase dashboard (Database, Extensions) and migrate again.

After the database is on the new image, re-index the knowledge base (it always replaces the table content): `cd backend/fastapi_ai && ../.venv/Scripts/python.exe scripts/embed_psychology_kb.py`, then check the chunk count at `/psychology/rag/health`. Patient memory is durable and is removed with `scripts/clear_patient_memory.py` (`--patient-id N` or `--all`; add `--yes`, or `--dry-run` to preview).

Owner checklist before merging 5a: (1) recreate or restore the dev database on the new image and run `make db-up`; (2) run `embed_psychology_kb.py` and confirm the chunk count matches the markdown; (3) run a therapy session and check the next session recalls it; (4) restart FastAPI and check memory is still there; (5) delete a test patient in the Django admin and check their memory rows are gone.

## Email notifications

Coordination messages are also emailed from a database outbox (Celery sends them, with a 5-minute sweep; a failed send is retried after 5, 10, 15 and 20 minutes, then marked failed). Settings in `backend/.env`: `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` and `FRONTEND_PUBLIC_URL` (used in the unsubscribe link). With `EMAIL_HOST` empty, Django uses the console backend and prints each email instead of sending it. In production the provider's sending domain needs SPF and DKIM records, or the mail lands in spam. Every email carries a one-click unsubscribe link (`/api/v1/notifications/unsubscribe`). Booking or cancelling a visit and a caregiver's family update also queue title-only emails to everyone involved except the person who acted, following each user's email switch.

## Account emails

Account emails (address verification, password reset, password-changed notice) are sent by the Celery task `users.send_account_email` through the email settings above, with links built from `FRONTEND_PUBLIC_URL`. Verification links last 3 days; reset links last `PASSWORD_RESET_TIMEOUT` seconds (3600). Reset and password-changed emails go only to verified addresses, and changing the password signs out the other sessions.
