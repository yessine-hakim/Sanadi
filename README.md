<p align="center">
  <img src="frontend/public/sanadi_logo.png" alt="Sanadi — AI-assisted diabetes care platform logo" width="280">
</p>

<h1 align="center">Sanadi</h1>

<p align="center">
  <strong>AI-assisted diabetes care platform</strong> — non-invasive screening, monitoring, nutrition, psychology, care coordination, medical document OCR, and clinical decision support.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Hackathon-Automate_or_Die-e63946" alt="Automate or Die Hackathon">
  <img src="https://img.shields.io/badge/Sector-Healthcare_%26_Pharma-2a9d8f" alt="Sector: Healthcare & Pharma">
  <a href="https://nextjs.org/"><img src="https://img.shields.io/badge/Frontend-Next.js-000000" alt="Next.js"></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/React-19-61dafb" alt="React"></a>
  <a href="https://www.typescriptlang.org/"><img src="https://img.shields.io/badge/TypeScript-3178c6" alt="TypeScript"></a>
  <a href="https://www.djangoproject.com/"><img src="https://img.shields.io/badge/API-Django-092e20" alt="Django"></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/AI-FastAPI-009688" alt="FastAPI"></a>
  <a href="https://www.postgresql.org/"><img src="https://img.shields.io/badge/DB-PostgreSQL-4169e1" alt="PostgreSQL"></a>
</p>

<p align="center">
  <strong>Automate or Die</strong> hackathon · July 17–19 · Sector: <strong>Healthcare &amp; Pharma</strong><br>
  Team <strong>Overclock</strong> — Edam Hakim, Yessine Hakim, Moez Touil, Nesrine Ghaddab
</p>

---

## Overview

**Sanadi** is a full-stack health technology project focused on **diabetes care**, **deep learning–assisted screening**, and **patient-centered digital health**. It combines a modern **React** and **Next.js** frontend with a **hybrid Python backend** (**Django** REST APIs and **FastAPI** for AI-heavy workloads), backed by **PostgreSQL**. The platform supports **API-driven** workflows, **medical document processing** and **OCR**, **nutrition automation** (including vision-based food analysis), and **role-based access control (RBAC)** for secure multi-user care scenarios.

Built for the **Automate or Die** hackathon (July 17–19, Healthcare & Pharma sector) by team **Overclock**: Edam Hakim, Yessine Hakim, Moez Touil, and Nesrine Ghaddab.
For a detailed feature matrix and team ownership, see [Features](https://citrine-gallon-8da.notion.site/58e0ec81b5c0828bb7950134d55c4566?v=d010ec81b5c08247a6430893c5067867).

---

## Features

- **Non-invasive screening** — multimodal signals (e.g. tongue, eye) and fusion pipelines for risk insight without routine blood tests where the stack supports it.
- **Monitoring and alerts** — longitudinal history, risk tiers, health alerts, and progression-oriented views.
- **Nutrition and activity** — glycemic-index–aware weekly **wellness** planning (meals + exercise), exercise scheduling, and agentic nutrition guidance; ingredient and portion cues via **computer vision** (e.g. **YOLO-World** / **Ultralytics** in the nutrition pipeline).
- **Psychology and engagement** — multimodal emotional support, therapeutic modes, and accessible UX patterns.
- **Care circle and clinic** — family and caregiver coordination, **medical document OCR** and extraction orchestration, and clinical decision support surfaces.
- **Security and governance** — **JWT** authentication, **RBAC**, and shared relational data between services.

---

## Tech Stack

Badges summarize the stack; pinned versions and extras live in `frontend/package.json`, `backend/pyproject.toml` plus each service's `pyproject.toml` and the lock `backend/uv.lock`, and related configs.

### Frontend

<p>
<a href="https://nextjs.org/"><img src="https://img.shields.io/badge/Next.js-000000?style=flat-square&logo=nextdotjs&logoColor=white" alt="Next.js"></a>
<a href="https://react.dev/"><img src="https://img.shields.io/badge/React_19-20232a?style=flat-square&logo=react&logoColor=61dafb" alt="React 19"></a>
<a href="https://www.typescriptlang.org/"><img src="https://img.shields.io/badge/TypeScript-3178c6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript"></a>
<a href="https://tailwindcss.com/"><img src="https://img.shields.io/badge/Tailwind_CSS-38B2AC?style=flat-square&logo=tailwindcss&logoColor=white" alt="Tailwind CSS"></a>
<a href="https://www.radix-ui.com/"><img src="https://img.shields.io/badge/Radix_UI-161618?style=flat-square&logo=radixui&logoColor=white" alt="Radix UI"></a>
<a href="https://pnpm.io/"><img src="https://img.shields.io/badge/pnpm-f69220?style=flat-square&logo=pnpm&logoColor=white" alt="pnpm"></a>
</p>

- **Next.js** (App Router), **React 19**, **TypeScript**
- **Tailwind CSS** and **Radix UI** primitives (see [frontend/package.json](frontend/package.json))
- **pnpm** for package management

### Backend

<p>
<a href="https://www.djangoproject.com/"><img src="https://img.shields.io/badge/Django-092E20?style=flat-square&logo=django&logoColor=white" alt="Django"></a>
<a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI"></a>
<a href="https://www.postgresql.org/"><img src="https://img.shields.io/badge/PostgreSQL-316192?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL"></a>
<a href="https://pytorch.org/"><img src="https://img.shields.io/badge/PyTorch-EE4C2C?style=flat-square&logo=pytorch&logoColor=white" alt="PyTorch"></a>
<a href="https://www.ultralytics.com/"><img src="https://img.shields.io/badge/Ultralytics-YOLO--World-1791CE?style=flat-square" alt="Ultralytics YOLO-World"></a>
</p>

- **Django** — authentication, **RBAC**, migrations, REST APIs, document metadata and orchestration ([backend/django_app/](backend/django_app/))
- **FastAPI** — OCR and extraction, screening inference, AI routes; **OpenAPI** documentation at `/docs` ([backend/fastapi_ai/](backend/fastapi_ai/))
- **PostgreSQL** — shared database for Django and FastAPI
- **PyTorch** and **Ultralytics YOLO-World** — model-backed screening and nutrition vision paths (see [backend/ARCHITECTURE.md](backend/ARCHITECTURE.md))

### Other tools

<p>
<a href="https://www.gnu.org/software/make/"><img src="https://img.shields.io/badge/Make-427819?style=flat-square&logo=gnu&logoColor=white" alt="GNU Make"></a>
<a href="https://github.com/astral-sh/uv"><img src="https://img.shields.io/badge/uv-DE5FE9?style=flat-square&logo=uv&logoColor=white" alt="uv"></a>
<a href="https://nodejs.org/"><img src="https://img.shields.io/badge/Node.js_22+-43853D?style=flat-square&logo=node.js&logoColor=white" alt="Node.js 22+"></a>
</p>

- **GNU Make** and [Makefile](Makefile) for repeatable backend lifecycle commands
- **`uv`** (Python) for fast local dependency installs in the provided Windows script
- **Node.js 22+** for the frontend toolchain

---

## Directory structure

| Path | Role |
|------|------|
| [frontend/](frontend/) | Next.js app, UI, client integration with Django and FastAPI |
| [backend/django_app/](backend/django_app/) | Auth, RBAC, REST, migrations |
| [backend/fastapi_ai/](backend/fastapi_ai/) | AI and OCR routes, FastAPI OpenAPI |
| [backend/.env.example](backend/.env.example) | Backend env template; copy to `backend/.env` |
| [scripts/start_backends_local.bat](scripts/start_backends_local.bat) | Local Django + FastAPI on Windows |

---

## Getting started

### Prerequisites

- **Python 3** with [`uv`](https://github.com/astral-sh/uv) (recommended by the local script) or an equivalent **pip** workflow
- **PostgreSQL** reachable via **`DATABASE_URL`**
- **Node.js 22+** and [pnpm](https://pnpm.io/) (`npm install -g pnpm`)
- **Docker** (optional) for Compose-based backends
- **GNU Make** (optional); on Windows you can use `choco install make` or run the underlying **batch** commands directly

### Environment variables

Copy [`backend/.env.example`](backend/.env.example) to `backend/.env`, then edit values for your machine (see the comments in the template). Required before local backend startup:

```bash
# macOS / Linux (repository root)
cp backend/.env.example backend/.env
```

```bat
REM Windows CMD (repository root)
copy backend\.env.example backend\.env
```

Variables are loaded by Django and FastAPI (see **`backend/django_app/core/settings.py`** and **`backend/fastapi_ai/core/config.py`**). At minimum set **`DATABASE_URL`**. Extended notes: [backend/README.md](backend/README.md).

Optional **frontend** overrides (defaults follow the current host on ports **8000** / **8001**; see [frontend/lib/auth.ts](frontend/lib/auth.ts)):

- `NEXT_PUBLIC_DJANGO_API_URL`
- `NEXT_PUBLIC_FASTAPI_API_URL`

### Backend setup

Both options below run [scripts/start_backends_local.bat](scripts/start_backends_local.bat): it installs dependencies with **`uv sync`** into **`backend/.venv`** (one uv workspace and one lock, `backend/uv.lock`, for both services), runs Django migrations, then launches **Django** on port **8000** and **FastAPI** on **8001**. You need **`backend/.env`** in place first (see [Environment variables](#environment-variables)). **Windows-only** (`start` launches separate console windows per service).

**Option A — GNU Make** (repository root)

```bash
make backend-local
```

**Option B — Run the script directly** (no Make). From the repository root in **Command Prompt** or **PowerShell**:

```bat
scripts\start_backends_local.bat
```

From **Git Bash** on Windows you can invoke the same file:

```bash
scripts/start_backends_local.bat
```

### Frontend setup

```bash
cd frontend
pnpm install
pnpm dev
```

Start the **backend** services first so authentication and **API** calls work end-to-end.

### Tests

```bash
cd frontend && pnpm test          # Vitest
make contract                     # needs Docker Desktop running (+ a POSIX sh on Windows)
```

`make contract` creates the throwaway database `sanadi_contract` in the `sanadi-db` container and checks the SQL and patient-access contract between Django and FastAPI; your dev database is never touched. On Windows, `make` needs a POSIX `sh` (Git Bash or WSL) as its shell, because the recipe sets `DATABASE_URL=...` inline. Running `pytest backend/contract_tests` yourself requires `DATABASE_URL` to be exported (a `backend/.env` value is deliberately not a fallback, and the guard refuses any database not named `*_contract`). Backend suites: see [backend/README.md](backend/README.md#-tests-and-contract-checks). The lock pins CPU-only PyTorch for Linux, so the FastAPI Docker image has no CUDA (see [backend/ARCHITECTURE.md](backend/ARCHITECTURE.md#8-runtime-notes)). An exported environment variable beats the same key in `backend/.env`.

### Service URLs

| Service | URL |
|---------|-----|
| Django API | http://localhost:8000 |
| FastAPI | http://localhost:8001 |
| FastAPI OpenAPI | http://localhost:8001/docs |

### Architecture (high level)

```mermaid
flowchart LR
  Browser[Browser]
  Next[Next.js_frontend]
  Django[Django_API]
  FastAPI[FastAPI_AI]
  DB[(PostgreSQL)]

  Browser --> Next
  Next --> Django
  Next --> FastAPI
  Django --> DB
  FastAPI --> DB
```

Django owns identity, **RBAC**, and relational data; FastAPI serves **AI**- and **OCR**-heavy paths. Both use the same **PostgreSQL** database. Extended design notes: [backend/ARCHITECTURE.md](backend/ARCHITECTURE.md).

### Demo deployment

The public demo (`https://sanadi.duckdns.org`) is started, deployed and stopped from the GitHub **Actions → Demo** workflow (run it from `main`): `up` deploys a ref once CI is green, `down` deallocates the VM. One-time setup and rollback are in [deploy/README.md](deploy/README.md).

### Documentation

- [backend/ARCHITECTURE.md](backend/ARCHITECTURE.md) — **JWT**, **RBAC**, documents **OCR** pipeline, screening models
- [backend/README.md](backend/README.md) — hybrid backend and Docker notes

---

## Acknowledgments

This project was completed under the supervision of **Mme Jihene Hlel**, **Mr Fedi Baccar**, and **Mme Widad Askri**, built by team **Overclock** for the **Automate or Die** hackathon (**2026**).

---

<p align="center">
  <sub>Sanadi · Team Overclock · Automate or Die · 2026</sub>
</p>
