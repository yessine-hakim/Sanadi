# Platform upgrade roadmap

Date: 2026-10-14 · Status: **order approved by the owner**; each phase still gets its own brainstorm → spec → plan → implementation cycle.

This follows the architecture cleanup (A removals and B boundary hardening, both merged). It covers the stack-level upgrades that make the biggest difference, and the order to do them in.

## Order

| Phase | Item | Why (what the code shows today) |
|---|---|---|
| 1 | **Reproducible builds** (item 4) | Every Python dependency is `>=`, so CI and production can install versions nobody tested. Fix: `uv lock` lockfiles per service (uv is already in the Dockerfile), pin Django to 5.2 LTS, and use one JWT library (PyJWT; Django's simplejwt already uses it) instead of `python-jose` in both services. (implemented: see plan 2026-10-14-reproducible-builds-and-demo-cd) |
| 1 | **CD pipeline** (item 5) | Images were pushed by hand to `ghcr.io/edamhakim/sanadi-*:latest` and deployed with manual scripts in `deploy/`. Built: images are built on the demo VM from the exact commit (no registry; the repo is private and GitHub Free package storage is too small), migrations run as a release step, and a one-click Demo up/down workflow is gated on green CI. Rollback = redeploy an older commit. (implemented: see plan 2026-10-14-reproducible-builds-and-demo-cd) |
| 2 | **Observability** (item 2) | There is no error tracking, no structured logs and no request ids, so a failure that crosses Django → FastAPI → LiteLLM cannot be followed. Fix: Sentry (Django, FastAPI, Next.js); JSON logs with a request id passed through every hop; LLM tracing through LiteLLM's Langfuse callback (prompts, cost, latency, therapist replies). |
| 3 | **Redis + Celery + beat** (item 1, = project E) | Wellness plan generation holds a Django gunicorn thread for up to 600 s, and document upload for up to 120 s. Agent triggers run in `threading.Thread(daemon=True)` (lost on restart, no retry). Nothing schedules `run_coordination_agent`. FastAPI keeps per-process state (psychology face caches), so it cannot run as replicas. Fix: jobs return `202` plus a job id; Celery workers with retries and `acks_late`; beat for periodic jobs; Redis for cache, rate-limit storage and shared short-lived state; gunicorn timeout back to about 30 s. **Open question:** where the worker runs. A: Django image calling FastAPI over HTTP (recommended). B: FastAPI image. C: both. |
| 4 | **Typed API contracts + data layer** (item 3) | The frontend makes about 41 hand-written `fetch` calls with no data layer. Fix: OpenAPI from FastAPI (built in) and Django (`drf-spectacular`), a generated TypeScript client, and a CI drift check (the project B idea extended to the frontend). Add TanStack Query (caching, retries, polling job status from phase 3). |
| 5 | **pgvector instead of Qdrant** (item 6) | One fewer service. Patient memories live beside patient data, so deleting a patient deletes their vectors. One backup covers everything. |
| 5 | **Asymmetric JWT** (item 8) | Django and FastAPI share one HS256 secret, so a compromised FastAPI can mint tokens. Fix: Django signs with a private key (RS256 or EdDSA) and FastAPI only verifies with the public key. |
| 5 | **Audit log of patient-data access** (item 9) | Who viewed which patient record, and when. Expected for a health app, and cheap once phase 2 exists. |
| 6 | **Project C: psychology affect perception and fusion** | Paused at brainstorm. Notes and open questions: [2026-10-14-psychology-affect-brainstorm.md](2026-10-14-psychology-affect-brainstorm.md). Benefits from phase 2 (Langfuse traces of the therapist) and phase 3 (background jobs). |

## Skipped by the owner

- **Item 7, media on Azure Blob Storage** (`django-storages` with signed URLs). Medical documents stay on the Docker volume on the VM, and Caddy keeps serving `/media`.

## Deliberately not planned

- Kubernetes/AKS, because one VM is enough.
- Splitting into more microservices.
- Kafka or RabbitMQ, because Redis is enough as a Celery broker at this scale.
- Django Channels or GraphQL, because polling or SSE is enough for job status.
- Async Django.

## Small items to fold into a phase

- `.dockerignore` for `backend/fastapi_ai`. The build context is about 822 MB; do not exclude `models/` blindly, because dev compose relies on baked weights.
- `backend/fastapi_ai/nutrition/app.py` looks like a second, unused FastAPI app with its own CORS setup. Verify, then delete.
- Frontend performance pass and god-page splits (`dashboard/psychology/_page.tsx` about 1,600 lines, the wellness-planner tab about 1,070 lines). These ride along with phase 4.
- Django pagination audit of list endpoints.
- The contract-test guard should handle a percent-encoded `dbname`.
- God-file splits (project D) ride along with whichever area a phase touches.

## Already done

- **LiteLLM proxy.** Every LLM call goes through `core/llm.py` and the proxy aliases `sanadi-small`, `sanadi-large`, `sanadi-embedding` and `sanadi-transcribe`. See the 2026-10-13 litellm-proxy spec.
- **A, removals.** The kids module (to be rebuilt later), Tesseract (Azure Document Intelligence only) and ElevenLabs TTS.
- **B, boundary hardening.** See the 2026-10-14 boundary-hardening spec: contract tests, the access rule in `users/access.py`, one DB pool, inference off the event loop, CPU-only torch, the frontend route list, Vitest and CI.
