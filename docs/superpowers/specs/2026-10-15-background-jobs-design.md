# Background jobs with Redis and Celery (phase 3)

Date: 2026-10-15 · Status: draft for review
Phase **3** of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md) (also called project E). It follows phase 1, reproducible builds and demo deploys, which is merged. Phase 2, observability, is paused at [brainstorm](2026-10-15-observability-brainstorm.md).

## Goal

Slow AI work leaves the HTTP request path, and work that must not be lost survives restarts and gets retried.

**Success criteria**
- Document upload, plan generation and day regeneration return `202` within normal request time. A worker does the AI call, and the client polls the existing detail endpoint until a final status.
- The three fire-and-forget agent triggers are durable Celery tasks with retries: nutrition skip (Django), crisis, and post-therapy-session coordination (FastAPI). Today they are `threading.Thread(daemon=True)` calls, the FastAPI ones running `asyncio.run` inside the thread.
- Celery beat runs the nightly coordination of every patient with active alerts, which nothing schedules today.
- A job left `pending` for more than 15 minutes ends `failed` with a reason, so the UI never spins forever.
- Gunicorn's `--timeout` drops from 600 s to 30 s.
- A contract test proves every task name FastAPI publishes is registered in the Django worker.

## Decisions (from the owner)

- **Redis and Celery,** with Celery beat. Rejected: a Postgres-backed queue (no scheduler or ecosystem); Dramatiq or RQ (fewer features); Kafka or RabbitMQ (overkill at this scale, and Redis is needed anyway).
- **The worker runs in the Django image.** Tasks call FastAPI over HTTP with `X-Internal-Key`, as Django already does, and save results through Django's ORM. Django owns the data and the job status, and FastAPI stays a pure AI service with no torch in the worker. Rejected: the worker in the FastAPI image (it duplicates the torch models in RAM, and FastAPI would write more into Django-owned tables); workers in both images (too much to operate on one VM).
- **No NestJS** (asked during brainstorming). It would be a third backend duplicating the access rule, the ORM layer and JWT verification, with no problem of its own to solve. Type safety between frontend and backend comes in phase 4 instead.
- **Job state lives on the domain rows** (`MedicalDocument.processing_status`, `WeeklyWellnessPlan.status`). There is no separate jobs table and no Celery result backend.

## Scope

**In:**
1. Redis and the Celery worker and beat services (dev and demo compose)
2. the Celery app and the tasks in Django
3. the three async endpoints and their new fields
4. FastAPI publishing agent triggers by task name
5. the stuck-job sweeper
6. gunicorn timeout
7. a minimal frontend polling helper and its three call sites
8. tests, including the task-name contract test
9. docs (`AGENTS.md`, `backend/ARCHITECTURE.md`, `backend/README.md`, `deploy/README.md`)

**Out:**
- TanStack Query and the typed client (phase 4).
- Observability (phase 2).
- Redis as a cache or rate-limit store (no current consumer; add when one exists).
- Moving psychology's in-process face caches to Redis (project C).
- Multiple queues or priorities.
- Celery Flower or another monitoring UI.

## Design

### 1. Services

- **`redis`:** image `redis:7-alpine`, pinned to an exact tag. It is internal only, with no published port in the demo compose and `127.0.0.1:6379` in dev. There is no persistence (`--save "" --appendonly no`): losing queued jobs on a Redis restart is acceptable for a demo, because the rows stay `pending` and the sweeper fails them visibly.
- **`worker`:** the Django image, with `command: celery -A core worker --loglevel=info --concurrency=4`, the same env file as `django_app`, and `depends_on` redis (started) and migrate (completed, in the demo compose). A healthcheck runs `celery -A core inspect ping`.
- **`beat`:** the Django image, with `command: celery -A core beat --loglevel=info`. Exactly one instance.
- **`REDIS_URL`:** a new env var, `redis://redis:6379/0` in compose, documented in both env examples. FastAPI uses the same URL as broker only.
- **The deploy health gate** in `remote-deploy.sh` waits for the worker healthcheck as well (through `up --wait`).

### 2. Celery app (Django)

- `core/celery.py` defines `app = Celery("sanadi")` configured from Django settings with the `CELERY_` namespace, plus `app.autodiscover_tasks()`. `core/__init__.py` imports it.
- Settings:
  - `CELERY_BROKER_URL = REDIS_URL`
  - `CELERY_TASK_ACKS_LATE = True`
  - `CELERY_WORKER_PREFETCH_MULTIPLIER = 1`
  - `CELERY_TASK_IGNORE_RESULT = True`
  - `CELERY_TASK_TIME_LIMIT = 900`
  - `CELERY_TASK_SOFT_TIME_LIMIT = 840`
  - `CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 1800}`, which must exceed the hard limit so `acks_late` does not double-run long jobs
  - `CELERY_TIMEZONE = TIME_ZONE`
  - in tests, `CELERY_TASK_ALWAYS_EAGER` with `EAGER_PROPAGATES` off; tests assert row state, not exceptions
- **Retry policy, shared by every task that calls FastAPI:**
  - retry only on `httpx.TimeoutException`, `httpx.ConnectError` and HTTP 503 or 502
  - `max_retries=3`, exponential backoff with jitter (base 30 s)
  - any other 4xx or 5xx marks the row `failed` at once
  - when retries are exhausted, the row is marked `failed`

### 3. Tasks (each idempotent, acting on an existing row by id)

| Task name | Module | Does | Skips if |
|---|---|---|---|
| `documents.process_upload(doc_id)` | `documents/tasks.py` | Reads the stored file, runs today's `process_document_upload` body (POST `/extraction/extract`), sets `completed`, or `failed` with `error_message` | Status is not `pending` |
| `nutrition.generate_plan(plan_id)` | `nutrition/tasks.py` | Builds the profile, POSTs `/wellness/weekly-plan/generate`, saves the days, sets `ready`, or `failed` with `generation_error` | Status is not `pending` |
| `nutrition.regenerate_day(plan_id, day)` | `nutrition/tasks.py` | The same call for one day (today's regenerate-day body), then clears `regenerating_day` | `regenerating_day != day` |
| `monitoring.coordinate_patient(patient_id, trigger)` | `monitoring/tasks.py` | POSTs `/agent/coordinate` with `{patient_id, trigger}` | Never; coordination is safe to repeat |
| `monitoring.coordinate_all(trigger="cron")` | `monitoring/tasks.py` | POSTs `/agent/coordinate/all`; the `run_coordination_agent` command calls the same function | Never |
| `jobs.fail_stuck()` | `core/tasks.py` | Marks documents and plans that have been `pending` for more than 15 min (by their update timestamp) as `failed` ("timed out"), and clears `regenerating_day` older than 15 min | — |

**Beat schedule:**
- `monitoring.coordinate_all` nightly at 02:00 `Africa/Tunis`
- `jobs.fail_stuck` every 5 min

**Timestamps:** `MedicalDocument` already has `updated_at` (`auto_now`). `WeeklyWellnessPlan` has none, so the migration adds `updated_at = DateTimeField(auto_now=True)`. The sweeper uses `updated_at` for both.

### 4. Endpoint changes

**`POST /api/v1/documents`:**
- Validation is unchanged and synchronous: type, size, patient access, and the `400`/`403`/`404` responses.
- It stores the file, creates the row with `processing_status=pending`, enqueues `documents.process_upload` **after the transaction commits** (`transaction.on_commit`), and returns `202` with the serialized document.
- Failure reasons reuse the existing `MedicalDocument.error_message` field, which the pipeline already fills on failure. No new document field.

**`POST /nutrition/wellness-plan/generate`:**
- If the patient already has a `pending` plan, it returns `202` with that plan and enqueues nothing.
- Otherwise it creates the plan with `status=pending`, enqueues `nutrition.generate_plan` on commit, and returns `202` with the plan.
- New nullable field `generation_error`.

**`POST /nutrition/wellness-plan/<id>/regenerate-day`:**
- Returns `409` if `regenerating_day` is already set.
- Otherwise it sets `regenerating_day` (new nullable small integer, the day index), enqueues on commit, and returns `202` with the plan.

**Unchanged:**
- Error detail strings: `ai_error_detail`, and the passthrough statuses as text in the `*_error` fields.
- Every GET endpoint.
- The migration adds `generation_error`, `regenerating_day` and `WeeklyWellnessPlan.updated_at` only. No data migration is needed: existing rows are already final.

### 5. FastAPI publishes by name

- Add `celery` (client) to `sanadi-fastapi`. A new `core/jobs.py` exposes `enqueue(name: str, *args) -> None`, which calls `Celery(broker=settings.redis_url).send_task(name, args=args)`, with the client created once.
- If Redis is unreachable, it logs a warning and returns. The caller never fails because of this: the trigger was best-effort before and stays non-blocking.
- These three call sites switch to `enqueue("monitoring.coordinate_patient", patient_id, <trigger>)`, and their thread and `asyncio.run` code is deleted:
  - `_fire_crisis_agent` and the thread that `PsqlCrisisStore` starts (`psychology/repositories.py`), with trigger `crisis`
  - `spawn_therapy_session_coordination` and `_fire_therapy_session_agent`, with trigger `therapy_session`; `_schedule_post_therapy_coordination` in `psychology/service.py` keeps calling it
  - Django's `_fire_nutrition_agent` thread in `nutrition/views.py` becomes `coordinate_patient.delay(patient_id, "nutrition_skip")`
- Task names live as constants in `core/jobs.py`: `COORDINATE_PATIENT = "monitoring.coordinate_patient"`.
- New setting `redis_url` (env `REDIS_URL`).

### 6. Gunicorn

- `--timeout 30 --graceful-timeout 35`, in both the Django Dockerfile `CMD` and the dev compose `command`.
- The OCR comment in the Dockerfile is replaced with the reason the thread count stays at 8: concurrency for normal requests.
- The demo compose inherits the image `CMD`.

### 7. Frontend

- `frontend/lib/poll.ts`: `pollUntil<T>(fetch: () => Promise<T>, isDone: (v: T) => boolean, opts?: {intervalMs?: number; timeoutMs?: number}) => Promise<T>`. The defaults are 2000 ms and 600000 ms. It rejects on timeout with a clear error and stops when the component unmounts (an `AbortSignal` option).
- Call sites:
  - **Document upload:** after `202`, poll `GET /api/v1/documents/<id>` until `completed` or `failed`. Show `error_message` on failure.
  - **Plan generation:** after `202`, poll `GET /nutrition/wellness-plan/<id>` until `ready` or `failed`.
  - **Day regeneration:** after `202`, poll the same endpoint until `regenerating_day` is null. Only that day shows its loading state.
- The existing loading UI is reused; no new components.

## Error handling

- Transient FastAPI errors are retried. Permanent ones fail the row with a readable reason (never a traceback).
- A worker crash re-delivers the job, and idempotent skips make the re-run harmless.
- If Redis is down when Django enqueues: the request still returns `202` and the row stays `pending`, so the sweeper fails it after 15 minutes. Django logs the enqueue error. No synchronous fallback.
- If Redis is down when FastAPI enqueues: FastAPI logs a warning and continues.

## Testing

**Django** (eager mode, FastAPI mocked at the `httpx` boundary):
- each endpoint returns `202` and makes the right status changes
- idempotency: running a task twice changes nothing more
- retry versus fail per error class (timeout, 503, 400, 500)
- the duplicate-generate guard (one pending plan)
- the regenerate-day `409`
- `fail_stuck` with timestamps moved into the past
- `on_commit` enqueue (`captureOnCommitCallbacks`)

**Contract test** (`backend/contract_tests/test_task_names.py`): every constant FastAPI's `core/jobs.py` publishes is a key in the Django Celery app's task registry.

**FastAPI:** `enqueue` swallows a broker error; the crisis store calls `enqueue` instead of starting a thread.

**Vitest:** `pollUntil` completes, fails on timeout, and stops on abort.

**Compose:** a local `docker compose up -d --wait redis worker beat` shows the worker healthy (`inspect ping`).

## Risks

- More moving parts: three containers and a broker. Mitigated by healthchecks, the deploy health gate and the sweeper.
- `acks_late` with a long task needs `visibility_timeout` greater than the task time limit; a misconfiguration would double-run jobs. The values are pinned above and idempotency covers it.
- The coordination round-trip (FastAPI → Redis → Django worker → FastAPI `/agent/coordinate`) adds latency to crisis coordination. That is acceptable: today the call is fire-and-forget, and nothing waits on it.
- The frontend contract changes from `201`/`200` with results to `202` plus polling. All three call sites change in the same phase, and phase 4 replaces the helper.
