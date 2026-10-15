# Background Jobs (Redis + Celery) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move document extraction, plan generation, day regeneration and the agent triggers out of HTTP requests and threads into durable Celery tasks, run by a worker in the Django image, with Redis as the broker and beat for schedules.

**Architecture:**
- Django owns every task (`<app>/tasks.py`). A task loads its row by id, calls FastAPI over HTTP with `X-Internal-Key` as today, and writes the result and the status to that row.
- Endpoints return `202`; the frontend polls existing detail endpoints.
- FastAPI only publishes messages by task name (`core/jobs.py`). A contract test proves the names match the worker's registry.

**Tech Stack:** Celery 5 with the Redis transport, `redis:7-alpine`, Django 5.2, DRF, httpx, uv workspace, Docker Compose, Next.js plus Vitest.

**Spec:** [docs/superpowers/specs/2026-10-15-background-jobs-design.md](../specs/2026-10-15-background-jobs-design.md)

## Global Constraints

- **Task names** (exact; the contract between FastAPI and the worker):
  - `documents.process_upload`
  - `nutrition.generate_plan`
  - `nutrition.regenerate_day`
  - `monitoring.coordinate_patient`
  - `monitoring.coordinate_all`
  - `jobs.fail_stuck`
- **Celery settings:**
  - `CELERY_TASK_ACKS_LATE = True`
  - `CELERY_WORKER_PREFETCH_MULTIPLIER = 1`
  - `CELERY_TASK_IGNORE_RESULT = True`
  - `CELERY_TASK_TIME_LIMIT = 900`
  - `CELERY_TASK_SOFT_TIME_LIMIT = 840`
  - `CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 1800}`
  - `CELERY_TIMEZONE = TIME_ZONE`
- **Retry policy:**
  - retry only on `httpx.TimeoutException`, `httpx.ConnectError`, and an HTTP 502 or 503 from FastAPI
  - `max_retries=3`, exponential backoff base 30 s with jitter
  - anything else, or retries exhausted, marks the row `failed`
- **Beat:** `monitoring.coordinate_all` nightly at 02:00 `Africa/Tunis`; `jobs.fail_stuck` every 5 minutes; stuck means `pending` (or `regenerating_day` set) with `updated_at` older than 15 minutes.
- **Env:** `REDIS_URL`, `redis://redis:6379/0` in compose. Redis image `redis:7-alpine` pinned to an exact patch tag at least two weeks old (today is 2026-10-15), run with `--save "" --appendonly no`. Dev publishes `127.0.0.1:6379:6379`; the demo publishes nothing.
- **Gunicorn:** `--timeout 30 --graceful-timeout 35` (Dockerfile `CMD` and dev compose `command`).
- **Enqueue only after commit:** `transaction.on_commit(lambda: task.delay(...))` in views.
- **Dependencies:** added with `uv add --package sanadi-django "celery[redis]>=5.4"` and `uv add --package sanadi-fastapi "celery[redis]>=5.4"`, run in `backend/`; commit `backend/uv.lock`.
- **Repo rules (AGENTS.md):**
  - never read `backend/.env`, `backend/litellm.env` or `litellm_config.yaml`
  - never migrate or test against the dev database; contract tests run through `make contract`
  - stage explicit paths only; no AI attribution in commits
  - venv `backend/.venv`
  - Django tests: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test --noinput`
  - FastAPI tests: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q`
- **Spec correction:** failure reasons for documents use the existing `MedicalDocument.error_message`. No `processing_error` field.

## Review Focus

1. **Enqueue racing the transaction:** a task that runs before the row commits finds nothing. Views must enqueue through `on_commit`. Pinned by `captureOnCommitCallbacks` tests in Tasks 3 and 4.
2. **Double submit:** two "generate" clicks must not start two jobs. One `pending` plan per patient. Pinned in Task 4.
3. **Redelivery after a worker crash:** `acks_late` re-runs the task, and a second run must change nothing. A "run twice" test per task in Tasks 2–4.
4. **Redis down when Django enqueues:** the user still gets `202`, the row stays `pending` and is swept to `failed`, and the error is logged, not a `500`. Pinned in Task 3.
5. **Leaving the page while polling:** polling must stop on unmount or timeout instead of leaking intervals. Pinned by Vitest abort and timeout tests in Task 7.

---

### Task 1: Redis, the Celery app, worker and beat containers

**Files:**
- Create: `backend/django_app/core/celery.py`, `backend/django_app/core/test_celery_config.py`
- Modify:
  - `backend/django_app/core/__init__.py`
  - `backend/django_app/core/settings.py`
  - `backend/django_app/pyproject.toml`
  - `backend/fastapi_ai/pyproject.toml`
  - `backend/uv.lock`
  - `backend/django_app/Dockerfile` (gunicorn line and comment)
  - `docker-compose.yml`
  - `docker-compose.demo.yml`
  - `backend/.env.example`
  - `backend/.env.demo.example`
  - `AGENTS.md` (architecture and commands)
  - `deploy/README.md` (the demo now runs `redis`, `worker` and `beat`; no new owner steps)
  - `backend/ARCHITECTURE.md` (a short "Background jobs" section)

**Interfaces:**
- Produces:
  - `core.celery.app` (Celery instance named `"sanadi"`, configured from Django settings with the `CELERY` namespace, `autodiscover_tasks()`)
  - `settings.REDIS_URL`
  - compose services `redis`, `worker` and `beat`, all using the Django image's env
  - `celery` importable in both workspace members

- [ ] **Step 1: Write the failing tests in `core/test_celery_config.py`** (`SimpleTestCase`)
  - `test_app_is_configured_from_settings`: `from core.celery import app`. Assert:
    - `app.main == "sanadi"`
    - `app.conf.task_acks_late is True`
    - `app.conf.worker_prefetch_multiplier == 1`
    - `app.conf.task_ignore_result is True`
    - `app.conf.task_time_limit == 900`
    - `app.conf.task_soft_time_limit == 840`
    - `app.conf.broker_transport_options["visibility_timeout"] == 1800`
    - `app.conf.timezone == "Africa/Tunis"`
  - `test_visibility_timeout_exceeds_hard_limit`: `app.conf.broker_transport_options["visibility_timeout"] > app.conf.task_time_limit`.
  - `test_broker_url_comes_from_redis_url`: `settings.CELERY_BROKER_URL == settings.REDIS_URL`, and `app.conf.broker_url == settings.REDIS_URL`.
  - `test_tests_run_tasks_eagerly`: `app.conf.task_always_eager is True` (test settings only).
- [ ] **Step 2: Run them; confirm they fail** (`ModuleNotFoundError: celery`).
- [ ] **Step 3: Implement**
  - Add the dependency to both members (Global Constraints).
  - Write `core/celery.py` and import `app` in `core/__init__.py` (`__all__ = ("celery_app",)` pattern).
  - Add the settings block: `REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")`, the Celery values from Global Constraints, and `CELERY_TASK_ALWAYS_EAGER = CELERY_TASK_EAGER_PROPAGATES = False`. Then set `CELERY_TASK_ALWAYS_EAGER = True` when `"test" in sys.argv`, in the same place the repo already detects tests if it does; otherwise add that one check.
  - `CELERY_BEAT_SCHEDULE` stays empty here; Tasks 2 and 5 add entries.
- [ ] **Step 4: Compose and image**
  - In both compose files, add `redis` (Global Constraints).
  - `worker`: same `build`/`image`, `env_file` and `environment` as `django_app`; `command: celery -A core worker --loglevel=info --concurrency=4`; healthcheck `["CMD", "celery", "-A", "core", "inspect", "ping", "-d", "celery@$$HOSTNAME"]`, interval 30s, timeout 10s, retries 5, start_period 30s; `depends_on: redis` (started) and, in demo, `migrate` (completed successfully).
  - `beat`: the same, but `command: celery -A core beat --loglevel=info`, no healthcheck, `depends_on: redis`.
  - Add `REDIS_URL: redis://redis:6379/0` to the `environment:` of `django_app`, `migrate` (demo), `worker`, `beat` and `fastapi_ai`.
  - Dockerfile gunicorn: `--timeout 30 --graceful-timeout 35`; replace the OCR comment with "8 threads keep normal requests concurrent; slow AI work runs in the Celery worker". Do the same in the dev compose `django_app.command`.
  - Env examples: add `REDIS_URL=redis://localhost:6379/0`, with a comment that compose overrides it.
- [ ] **Step 5: Verify**
  - `manage.py test core.test_celery_config` passes, and the full Django suite stays green.
  - `SANADI_SHA=test docker compose -f docker-compose.demo.yml config --quiet` exits 0 (a temporary empty `backend/litellm.env` only if absent, deleted after).
  - `docker compose up -d --wait redis worker beat`, then `docker compose ps` shows `worker` healthy, then `docker compose stop worker beat redis`. The worker reaches the dev database only through Django settings and runs no migrations.
- [ ] **Step 6: Commit** — `feat(jobs): Redis broker, Celery app, worker and beat services; gunicorn timeout 30s`

---

### Task 2: The retry helper and the coordination tasks

**Files:**
- Create: `backend/django_app/core/ai_tasks.py`, `backend/django_app/monitoring/tasks.py`, `backend/django_app/monitoring/test_tasks.py`
- Modify:
  - `backend/django_app/monitoring/management/commands/run_coordination_agent.py`, which calls the shared function
  - `backend/django_app/nutrition/views.py`, where `_fire_nutrition_agent` and the thread are deleted
  - `backend/django_app/core/settings.py`, adding the nightly beat entry

**Interfaces:**
- Consumes: `core.celery.app` from Task 1.
- Produces:
  - `core.ai_tasks.is_transient(exc: BaseException) -> bool`, which is true for `httpx.TimeoutException`, `httpx.ConnectError`, and an `httpx.HTTPStatusError` with status 502 or 503
  - `core.ai_tasks.AI_TASK_OPTIONS: dict`, `{"bind": True, "max_retries": 3}`
  - `core.ai_tasks.retry_or_fail(task, exc: BaseException, fail: Callable[[str], None]) -> None`. It calls `task.retry(exc=exc, countdown=backoff)` (which raises) when the error is transient and `task.request.retries < task.max_retries`; otherwise it calls `fail(reason)` and returns. `backoff = 30 * 2**retries + random.uniform(0, 10)`. The reason is `ai_error_detail(exc.response)` for HTTP errors and `f"AI service unavailable: {type(exc).__name__}"` otherwise; never a traceback.
  - Task `monitoring.coordinate_patient(patient_id: int, trigger: str)`: POSTs `{AI_SERVICE_URL}/agent/coordinate` with `{"patient_id", "trigger"}`, `X-Internal-Key` and a 120 s timeout. On a permanent failure, `fail` only logs a warning.
  - Task `monitoring.coordinate_all(trigger: str = "cron")`: POSTs `/agent/coordinate/all` with the same retry behaviour.
  - Function `monitoring.tasks.run_coordinate_all(trigger: str) -> dict`, the body shared by the task and the management command.

- [ ] **Step 1: Write failing tests in `monitoring/test_tasks.py`** (patch `monitoring.tasks.httpx.post`):
  - `test_coordinate_patient_posts_trigger`: `coordinate_patient.delay(7, "nutrition_skip")` posts once to `/agent/coordinate` with JSON `{"patient_id": 7, "trigger": "nutrition_skip"}` and the internal key header.
  - `test_transient_error_retries_then_gives_up`: post raises `httpx.ConnectTimeout` every time; after the call the mock was called 4 times (1 + 3 retries). Patch `random.uniform` to 0 and the countdown is irrelevant in eager mode.
  - `test_permanent_error_does_not_retry`: post returns a 400 `HTTPStatusError`; called once.
  - `test_is_transient_classes`: true for `httpx.ReadTimeout`, `httpx.ConnectError`, 502 and 503; false for 400, 500 and `ValueError`.
  - `test_nutrition_skip_enqueues_coordination`: drive the existing skip endpoint, the meal or exercise status set to `skipped`, using the test helpers the nutrition tests already use. With `captureOnCommitCallbacks(execute=True)` and `coordinate_patient.delay` patched, assert it was called with `(patient_id, "nutrition_skip")` and that no `threading.Thread` was started (patch `threading.Thread` to fail if called).
  - `test_command_uses_shared_function`: `call_command("run_coordination_agent", trigger="manual")` calls `monitoring.tasks.run_coordinate_all("manual")` (patched).
- [ ] **Step 2: Run; confirm failures.**
- [ ] **Step 3: Implement** the interfaces above.
  - `_maybe_trigger_agent_on_skip(patient_id)` becomes `transaction.on_commit(lambda: coordinate_patient.delay(patient_id, "nutrition_skip"))`.
  - Add `CELERY_BEAT_SCHEDULE["coordinate-all-nightly"] = {"task": "monitoring.coordinate_all", "schedule": crontab(hour=2, minute=0), "kwargs": {"trigger": "cron"}}`.
- [ ] **Step 4: Run the Django suite.** Expected: all green.
- [ ] **Step 5: Commit** — `feat(jobs): durable coordination tasks with retry policy; nightly beat; drop the nutrition agent thread`

---

### Task 3: Asynchronous document extraction

**Files:**
- Create: `backend/django_app/documents/tasks.py`, `backend/django_app/documents/tests/test_upload_async.py`
- Modify:
  - `backend/django_app/documents/services/pipeline.py`: split `process_document_upload`
  - `backend/django_app/documents/views.py`, around lines 161-213 (`DocumentListCreateView.post`)
  - the existing tests that call `process_document_upload` or assert `201` on upload: `test_pipeline_ai_errors.py`, `test_pipeline_lab_results.py`, `test_pipeline_medications.py`, `test_pipeline_observability.py`, `test_upload_errors.py`
  - `backend/django_app/documents/services/storage.py`: add a reader

**Interfaces:**
- Consumes: `core.ai_tasks.retry_or_fail` and `AI_TASK_OPTIONS` (Task 2).
- Produces:
  - `pipeline.store_upload(doc, file_bytes: bytes, mime_type: str) -> None`, which validates MIME and size and raises `UploadRejected` exactly as today, then calls `upload_medical_file`
  - `pipeline.extract_document(doc) -> None`, which reads the bytes back from storage and does today's FastAPI call and persistence. A transient failure re-raises; a permanent failure sets `processing_status=failed` and `error_message`, as the current except-branch does.
  - `storage.read_medical_file(storage_path: str) -> bytes`
  - task `documents.process_upload(doc_id: str)`: skips unless the status is `pending`, calls `extract_document`, and on an exception uses `retry_or_fail` with `fail` = set `failed` and `error_message`
  - `POST /api/v1/documents` returns `202` with `MedicalDocumentSerializer(doc).data`, `processing_status == "pending"`

- [ ] **Step 1: Write failing tests in `test_upload_async.py`** (patch `documents.services.pipeline.httpx.Client`, as the existing pipeline tests do):
  - `test_upload_returns_202_and_enqueues_after_commit`: within `captureOnCommitCallbacks(execute=False)`, the response is 202, the body's `processing_status == "pending"`, there is one callback, and `process_upload.delay` is not yet called (patch it). Run the callbacks and assert it was called with `str(doc.pk)`.
  - `test_task_completes_document`: create a pending doc with stored bytes and a successful extraction mock. Run `process_upload(str(doc.pk))`; status `completed`, `extracted_json` saved.
  - `test_task_twice_is_noop`: run it twice; the extraction mock is called once.
  - `test_permanent_ai_error_fails_with_reason`: FastAPI returns 422; status `failed`, `error_message` non-empty with no `"Traceback"`.
  - `test_transient_error_retries_then_fails`: `ConnectError` every time; 4 calls, then `failed`.
  - `test_bad_mime_still_400`: unsupported type gives 400 and no document row left, as today.
  - `test_broker_down_still_202`: patch `process_upload.delay` to raise `kombu.exceptions.OperationalError`, then run on-commit callbacks. Response 202, row `pending`, and an error is logged (`assertLogs("documents", "ERROR")`); no 500. Wrap the `delay` call in the on-commit lambda in try/except plus `logger.exception`.
- [ ] **Step 2: Run; confirm failures.**
- [ ] **Step 3: Implement.**
  - The view calls `store_upload` synchronously, inside the existing try (keep the `FileExistsError` and `UploadRejected` handling).
  - Then it registers the on-commit enqueue and returns 202.
  - Update the existing tests to call `store_upload` and then `extract_document` (or the task), and to expect 202 where they asserted 201. Keep each test's original assertion intent.
- [ ] **Step 4: Run the Django suite and `make contract`.** All green.
- [ ] **Step 5: Commit** — `feat(jobs): document extraction runs in the worker; upload returns 202`

---

### Task 4: Asynchronous plan generation and day regeneration

**Files:**
- Create:
  - `backend/django_app/nutrition/tasks.py`
  - `backend/django_app/nutrition/migrations/00XX_plan_job_fields.py`, via `makemigrations`
  - `backend/django_app/nutrition/test_plan_jobs.py`
- Modify:
  - `backend/django_app/nutrition/models.py` (`WeeklyWellnessPlan`)
  - `backend/django_app/nutrition/views.py` (`WellnessPlanGenerateView`, `WellnessPlanRegenerateDayView`, `_serialize_wellness_plan`)
  - `backend/django_app/nutrition/tests.py`, the existing generate and regenerate tests

**Interfaces:**
- Consumes: Task 2's helper; the existing `_build_wellness_profile` and `_persist_wellness_plan`.
- Produces:
  - Model fields:
    - `generation_error = TextField(blank=True, default="")`
    - `regenerating_day = PositiveSmallIntegerField(null=True, blank=True)`
    - `updated_at = DateTimeField(auto_now=True)`
  - The serializer exposes `status`, `generation_error` and `regenerating_day`.
  - Task `nutrition.generate_plan(plan_id: int)`: skips unless `pending`; POSTs `/wellness/weekly-plan/generate` with `plan.clinical_snapshot` and a 600 s timeout; `_persist_wellness_plan` sets `ready`. `fail` sets `failed` and `generation_error`.
  - Task `nutrition.regenerate_day(plan_id: int, day_index: int)`: skips unless `plan.regenerating_day == day_index`; POSTs with `{**clinical_snapshot, "day_index": day_index}` and a 180 s timeout; persists; clears `regenerating_day`. `fail` clears `regenerating_day` and sets `generation_error`.
  - `POST .../generate`:
    - If the patient already has a `pending` plan, return `202` with it.
    - Otherwise `update_or_create` the row for `(patient, week_start)` with `status=pending`, `clinical_snapshot=profile` and `generation_error=""`, enqueue on commit, and return `202`.
    - Today's flow overwrites a same-week plan, so the current-plan view falls back while it regenerates. Accepted.
  - `POST .../<id>/regenerate-day`:
    - Same validation as today (`400` for `day_index`, `404`).
    - `409` with `{"detail": "A day is already being regenerated."}` if `regenerating_day` is set.
    - Otherwise set it, enqueue on commit, and return `202`.

- [ ] **Step 1: Write failing tests in `test_plan_jobs.py`** (patch `nutrition.tasks.httpx.post`):
  - `test_generate_returns_202_pending_and_enqueues_on_commit`
  - `test_second_generate_returns_same_pending_plan`: two POSTs give the same `id`, one row, one enqueue.
  - `test_generate_task_marks_ready`, and `test_generate_task_twice_is_noop`: the second run does not POST.
  - `test_generate_permanent_error_fails_with_reason`: 422 gives `failed`, `generation_error` non-empty.
  - `test_regenerate_day_202_sets_flag`, `test_regenerate_day_conflict_409`, `test_regenerate_task_clears_flag`, `test_regenerate_task_skips_when_flag_differs`
  - `test_regenerate_failure_clears_flag_keeps_plan_ready`
- [ ] **Step 2: Run; confirm failures.**
- [ ] **Step 3: Implement.** Run `makemigrations nutrition` with the test settings; never run `migrate` on the dev database. Update `nutrition/tests.py`'s generate and regenerate tests from 201/200 to the 202 flow, keeping `WellnessPlanAiErrorTests`' error-text intent, now asserted on `generation_error` after running the task.
- [ ] **Step 4: Run the Django suite, `make contract`, and `manage.py makemigrations --check --dry-run`.** All green, no missing migrations.
- [ ] **Step 5: Commit** — `feat(jobs): plan generation and day regeneration run in the worker; 202 with one pending plan per patient`

---

### Task 5: Stuck-job sweeper

**Files:**
- Create: `backend/django_app/core/tasks.py`, `backend/django_app/core/test_fail_stuck.py`
- Modify: `backend/django_app/core/settings.py`, adding the beat entry

**Interfaces:**
- Produces: task `jobs.fail_stuck() -> dict` (counts per kind). It:
  - marks documents with `processing_status=pending` and `updated_at < now - 15 min` as `failed`, with `error_message="Processing timed out."`
  - marks plans with `status=pending` and `updated_at` older than 15 min as `failed`, with `generation_error="Generation timed out."`
  - clears stale `regenerating_day` on plans whose `updated_at` is older than 15 min, setting `generation_error="Regeneration timed out."`
  - uses queryset `update()`, so `auto_now` does not refresh the timestamp being tested; set `updated_at=now` explicitly in the update
- Beat: `CELERY_BEAT_SCHEDULE["fail-stuck-jobs"] = {"task": "jobs.fail_stuck", "schedule": 300.0}`.

- [ ] **Step 1: Write failing tests:** `test_old_pending_document_fails`, `test_recent_pending_untouched`, `test_old_pending_plan_fails`, `test_stale_regenerating_day_cleared`, `test_completed_rows_untouched`. Move timestamps with `Model.objects.filter(pk=..).update(updated_at=past)`.
- [ ] **Step 2: Run; confirm failures. Step 3: Implement. Step 4: Run the Django suite.**
- [ ] **Step 5: Commit** — `feat(jobs): sweep jobs stuck in pending for over 15 minutes`

---

### Task 6: FastAPI publishes by task name

**Files:**
- Create:
  - `backend/fastapi_ai/core/jobs.py`
  - `backend/fastapi_ai/tests/test_jobs.py`
  - `backend/contract_tests/test_task_names.py`
- Modify:
  - `backend/fastapi_ai/core/config.py`, adding `redis_url: str = "redis://localhost:6379/0"`
  - `backend/fastapi_ai/psychology/repositories.py`, removing `_fire_crisis_agent`, `_fire_therapy_session_agent`, `threading` and `asyncio.run`

**Interfaces:**
- Consumes: the task name `monitoring.coordinate_patient` (Task 2).
- Produces:
  - `core.jobs.COORDINATE_PATIENT = "monitoring.coordinate_patient"`
  - `core.jobs.PUBLISHED_TASKS: frozenset[str]`, all names FastAPI sends
  - `core.jobs.enqueue(name: str, *args) -> None`:
    - a lazily created `Celery(broker=settings.redis_url)`, whose `send_task(name, args=list(args))` is called
    - asserts `name in PUBLISHED_TASKS`
    - on any exception, logs a warning and returns
  - `spawn_therapy_session_coordination(patient_id)` becomes `enqueue(COORDINATE_PATIENT, int(patient_id), "therapy_session")`
  - the crisis store's thread becomes `enqueue(COORDINATE_PATIENT, event.patient_id, "crisis")`

- [ ] **Step 1: Write failing tests:**
  - **`tests/test_jobs.py`:**
    - `test_enqueue_sends_by_name`: patch `core.jobs._client` to a mock; `send_task` is called with `("monitoring.coordinate_patient", args=[7, "crisis"])`.
    - `test_enqueue_swallows_broker_errors`: `send_task` raises `ConnectionError`; no exception, a warning is logged.
    - `test_crisis_store_enqueues_instead_of_thread`: patch `threading.Thread` to fail if called and patch `enqueue`. Drive `PsqlCrisisStore` with a fake pool, matching how the existing psychology tests stub the pool, and assert `enqueue` was called with `(COORDINATE_PATIENT, pid, "crisis")`.
  - **`contract_tests/test_task_names.py`:** `test_every_published_task_is_registered`. Import `core.celery.app` from Django (the conftest already sets up Django) and `jobs.PUBLISHED_TASKS` from FastAPI (namespaced import as the other contract tests do), call `app.loader.import_default_modules()`, then assert `PUBLISHED_TASKS <= set(app.tasks)`. Also add a planted case: a fake name is reported missing.
- [ ] **Step 2: Run; confirm failures. Step 3: Implement. Step 4:** Run the FastAPI suite (the 3 `test_litellm_config.py` failures are known only if the owner's example-file move is still uncommitted; report it) and `make contract`.
- [ ] **Step 5: Commit** — `feat(jobs): FastAPI publishes agent triggers by task name; contract test for task names`

---

### Task 7: Frontend polling

**Files:**
- Create: `frontend/lib/poll.ts`, `frontend/lib/poll.test.ts`
- Modify:
  - `frontend/lib/documents-api.ts`: `uploadDocument` returns the 202 body; add `getDocument(id)` if missing
  - `frontend/lib/wellness-api.ts`: add `getWellnessPlanById(id)` for `GET /nutrition/wellness-plan/<id>`; the type gains `status`, `generation_error` and `regenerating_day`
  - `frontend/components/care-circle/medical-documents-section.tsx` (~line 125)
  - `frontend/app/dashboard/nutrition/wellness-planner/wellness-planner-tab-content.tsx` (~lines 922-950)

**Interfaces:**
- Produces: `pollUntil<T>(fetcher: () => Promise<T>, isDone: (v: T) => boolean, opts?: { intervalMs?: number; timeoutMs?: number; signal?: AbortSignal }): Promise<T>`, with defaults 2000 and 600000. It rejects with `Error("Timed out waiting for the job to finish")` on timeout and with the signal's reason on abort. A fetch error during polling is retried until the timeout, not rejected immediately.

- [ ] **Step 1: Write failing Vitest tests in `poll.test.ts`** (fake timers):
  - `resolves when isDone becomes true` (third poll)
  - `rejects on timeout`
  - `stops polling after abort`: no further fetch calls after `abort()`, rejects
  - `keeps polling through a transient fetch error`
- [ ] **Step 2: Run `pnpm test`; confirm failures. Step 3: Implement** `poll.ts`, then wire the call sites:
  - **Upload:** after `uploadDocument`, `pollUntil(() => getDocument(doc.id), d => d.processing_status !== "pending")`; on `failed`, show `error_message` in the section's existing error UI.
  - **Generate:** `pollUntil(() => getWellnessPlanById(plan.id), p => p.status !== "pending")`; on `failed`, show `generation_error`.
  - **Regenerate day:** `pollUntil(..., p => p.regenerating_day === null)`.
  - Each call site creates an `AbortController` aborted on unmount (`useEffect` cleanup or the component's existing pattern).
- [ ] **Step 4:** `cd frontend && pnpm test && pnpm exec tsc --noEmit && pnpm build`. All green.
- [ ] **Step 5: Commit** — `feat(frontend): poll document and plan jobs until they finish`

Docs for the whole plan (`AGENTS.md`, `backend/ARCHITECTURE.md`, env examples, `deploy/README.md` mention of the new containers) land in Task 1. Each later task updates `backend/ARCHITECTURE.md`'s job list only if its task adds an entry that file lists.
