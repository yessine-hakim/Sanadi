# ⚙️ Sanadi Backend (Hybrid)

[![Django](https://img.shields.io/badge/django_app-Django-092e20)](https://www.djangoproject.com/)
[![FastAPI](https://img.shields.io/badge/fastapi_ai-FastAPI-009688)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/DB-PostgreSQL-4169e1)](https://www.postgresql.org/)

Hybrid stack: **`django_app`** (identity, RBAC, relational data) and **`fastapi_ai`** (AI inference and multimodal routes) share one **PostgreSQL** database.

**Related:** [README](../README.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [features.md](../features.md)

---

## 🐳 Run with Docker

1. Set your database connection in **`backend/.env`** as `DATABASE_URL` (the default points at the Compose `db` service; run `docker compose up -d --wait db`).
2. Set up the LLM proxy config first (compose fails without it): from the repository root run `cp litellm_config.yaml.example litellm_config.yaml` and `cp backend/litellm.env.example backend/litellm.env`, and edit both. Details in [LLM proxy](#-llm-proxy).
3. From the **repository root**:

```bash
docker compose up --build
```

---

## 🔀 LLM proxy

All model calls (FastAPI, Django, kids chat) go through one **LiteLLM proxy** by alias (`sanadi-small`, `sanadi-large`, `sanadi-embedding`, `sanadi-transcribe`, `sanadi-groq`). Provider and deployment names live only in the proxy config.

1. From the repository root: `cp litellm_config.yaml.example litellm_config.yaml` (gitignored) and set your real provider/deployment names in it.
2. `cp backend/litellm.env.example backend/litellm.env` (gitignored) and fill in `LITELLM_MASTER_KEY` (must start with `sk-`) plus the provider keys the config reads (`AZURE_OPENAI_*`, `GROQ_API_KEY`). Provider keys live only in this file, which is the only env file the proxy container sees. In **`backend/.env`** set `LLM_API_KEY` to the **same value** as `LITELLM_MASTER_KEY`.
3. Start it: `docker compose up -d litellm`. The apps reach it at `LLM_BASE_URL` (`http://litellm:4000/v1` in Compose).
4. To swap provider, edit the `model:` line of the alias in `litellm_config.yaml` and restart the `litellm` service. No application code or alias change is needed.

---

## 🌐 Local service URLs

| Service | URL |
|---------|-----|
| Django API | http://localhost:8000 |
| FastAPI AI | http://localhost:8001 |
| FastAPI OpenAPI | http://localhost:8001/docs |

---

## 📚 Further reading

- [ARCHITECTURE.md](ARCHITECTURE.md) — JWT contract, OCR pipeline, screening layout
- [../README.md](../README.md) — full install, `make`, and `scripts/start_backends_local.bat`
