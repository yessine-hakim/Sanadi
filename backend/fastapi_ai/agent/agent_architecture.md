# Sanadi Care Coordination Agent — Architecture

This document describes the **care coordination agent** under `backend/fastapi_ai/agent/`. It is a **multi-agent, single-orchestrator** pipeline, all running in-process: a **ContextAgent** reads allowed patient data directly from the shared DB pool, a **RiskReasoner** LLM (the **`sanadi-large`** alias on the LLM gateway) produces structured coordination output, and a **DispatchAgent** deterministically routes the pre-drafted messages to the right recipients and writes them.

---

## 1. Purpose

The agent **proactively coordinates care** by:

1. Loading **allowed** patient context (nutrition / weekly plan and activity adherence, psychology, care team).
2. Producing **role-specific draft messages** (patient nudge, caregiver update, doctor summary) keyed off a **trigger** (meal skip, therapy end, crisis, etc.).
3. **Persisting** those messages as **Monitoring health alerts** (patient + doctor) and **Care Circle family updates** (each linked caregiver).

It does **not** consume formal **screening outputs** or **risk-assessment** feeds as model input. The output field name `risk_tier` in JSON is **coordination urgency** inferred from the allowed context only, not a clinical stratification score from the monitoring fusion engine.

---

## 2. High-level layout

| Piece | Role | LLM |
|--------|------|-----|
| **FastAPI** (`agent/router.py`) | HTTP entry: `POST /agent/coordinate`, `POST /agent/coordinate/all` (both gated by a shared `X-Internal-Key` header — see `core/internal_auth.py` — since these carry no user JWT) | — |
| **Orchestrator** (`orchestrator.py`) | End-to-end run: Context → cooldown guard → RiskReasoner → cooldown claim → Dispatch | — |
| **`agent/data_access.py`** | Plain functions against the shared `core.db` connection pool: `get_nutrition_summary`, `get_psychology_state`, `get_care_team`, `dispatch_update` | — |
| **`agent/cooldown.py`** | `monitoring_agentcoordinationrun`-backed cooldown read + atomic claim | — |
| **ContextAgent** (`agents/context_agent.py`) | `asyncio.gather` of three `asyncio.to_thread`-wrapped DB reads → `PatientContext` | **None** |
| **RiskReasonerAgent** (`agents/risk_reasoner_agent.py`) | LLM gateway chat completion (`response_format: json_object`) → `ReasoningOutput` | **LLM gateway** · alias **`sanadi-large`** (`settings.llm_model_large`) |
| **DispatchAgent** (`agents/dispatch_agent.py`) | Deterministic recipient routing (no LLM) → one `data_access.dispatch_update` call per recipient → `DispatchResult` | **None** |

**Authentication:** RiskReasoner calls the LLM gateway (`core/llm.py`, `large` tier, via the LiteLLM proxy). Only one LLM call per run now (DispatchAgent makes no LLM call — see §9).

There is no subprocess, MCP session, or JSON-RPC boundary anywhere in this pipeline: `data_access.py` and `cooldown.py` call the same shared `psycopg_pool.ConnectionPool` (`core.db.get_connection_pool()`) that the rest of `fastapi_ai` already uses, via `asyncio.to_thread` since that pool is synchronous.

---

## 3. End-to-end sequence

```mermaid
flowchart LR
  subgraph entry [Triggers]
    HTTP["POST /agent/coordinate"]
    DJ["Django: nutrition skip"]
    CR["Cron: /coordinate/all"]
    PSY["Psychology: crisis / therapy end"]
  end
  ORC[run_coordination]
  CTX[ContextAgent]
  DA[(data_access.py)]
  RR[RiskReasonerAgent]
  DP[DispatchAgent]
  DB[(PostgreSQL)]

  entry --> ORC
  ORC --> CTX
  CTX --> DA
  ORC --> RR
  RR --> DP
  DP --> DA
  DA --> DB
```

**Ordered steps inside `run_coordination`:**

1. **ContextAgent** — parallel DB reads (`get_nutrition_summary`, `get_psychology_state`, `get_care_team`) → `PatientContext`.
2. **Cooldown guard (cheap, non-atomic)** — may **return early** without calling the reasoner (see §6). Not the real gate; just avoids burning an LLM call in the common uncontested case.
3. **RiskReasonerAgent** — `risk_reasoner_agent.run(ctx, trigger)` → `ReasoningOutput`.
4. **Optional no-dispatch exit** — if `should_dispatch` is false and trigger is not force-dispatched, return without dispatch (see §6).
5. **Cooldown claim (atomic)** — for cooldown-gated triggers, an atomic UPSERT that closes the read-then-write race between step 2 and the actual dispatch (see §6).
6. **DispatchAgent** — `dispatch_agent.run(reasoning, care_team, trigger)` → deterministic routing + `data_access.dispatch_update` calls.

---

## 4. HTTP API (FastAPI)

Mounted in `main.py` with prefix **`/agent`**. Both routes require a valid **`X-Internal-Key`** header (`core.internal_auth.require_internal_key`) — they carry no user JWT and are called server-to-server by Django, so they are **not** reverse-proxied publicly (see the repo-root `Caddyfile`).

| Method | Path | Body | Purpose |
|--------|------|------|---------|
| `POST` | `/agent/coordinate` | `CoordinateRequest`: `patient_id`, `trigger` | Run for one patient |
| `POST` | `/agent/coordinate/all` | `CoordinateAllRequest`: `trigger` (`cron` \| `manual`) | Batch: distinct `patient_id` from **active** `monitoring_healthalert` rows in the **last 24 hours** |

**`POST /coordinate/all` implementation notes:**

- Uses **`core.db.get_connection_pool()`** (same app DB as Django/FastAPI, same pool as `data_access.py`). Returns **503** if the pool is unavailable.
- Iterates patients sequentially; collects **per-patient errors** in `CoordinateAllResponse.errors` without failing the whole batch.

**Triggers** (`CoordinateRequest.trigger`):

| Value | Typical meaning |
|--------|------------------|
| `nutrition_skip` | Patient marked a meal or exercise session skipped (wellness planner) |
| `therapy_session` | Therapy session ended; post-session summaries (psychology service) |
| `crisis` | Psychology crisis event persisted |
| `cron` / `manual` | Scheduled batch (`/coordinate/all`) or explicit single-patient run; see §6 for **cooldown** vs event-driven triggers |

`django_app/monitoring/management/commands/run_coordination_agent.py` defaults `--trigger` to `cron`, matching the FastAPI body's `Literal["cron", "manual"]`.

---

## 5. Data contracts (`schemas.py`)

- **`PatientContext`** — `patient_id`, `nutrition` (dict), `psychology` (dict), `care_team` (dict).
  No monitoring/screening/risk-assessment payloads in this object.

- **`ReasoningOutput`** — `patient_id`, `risk_tier`, `priority_level`, `key_signals`, `should_dispatch`, `patient_nudge`, `caregiver_update`, `doctor_summary`.

- **`DispatchResult`** — `patient_id`, `messages_dispatched`, `recipients` (list of recipient types successfully dispatched).

- **`CoordinateResponse`** — `status`, `patient_id`, `messages_dispatched`, `trigger`, optional `risk_tier`, `skipped_reason` when skipped or no dispatch.

- **`CoordinateAllResponse`** — `patients_processed`, `messages_dispatched`, `errors` (string messages for failed patients).

---

## 6. Cooldown and "force dispatch"

Implemented in `orchestrator.py` + `agent/cooldown.py` (`COOLDOWN_MINUTES = 30`), backed by the dedicated `monitoring_agentcoordinationrun` table (one row per patient; Django migration `monitoring/migrations/0007_agentcoordinationrun.py`, written directly by FastAPI via raw `psycopg` — same shared-DB pattern as `RiskAssessment`/`HealthAlert`).

**Cooldown applies only when:**

- `open_crisis == 0` (from `get_psychology_state`), **and**
- `trigger` is **not** in `{"nutrition_skip", "crisis", "therapy_session"}`.

**Two-phase gate, to close a concurrency race that used to exist:**

1. **Cheap read** (`cooldown.read_last_run` + `cooldown.is_cooled_down`), right after ContextAgent, before the reasoner runs — pure optimization, skips an LLM call in the common case. Not safe against races on its own.
2. **Atomic claim** (`cooldown.try_claim_run`), right after the reasoner decides to dispatch, immediately before `DispatchAgent` runs — a single `INSERT ... ON CONFLICT (patient_id) DO UPDATE ... WHERE last_run_at IS NULL OR last_run_at < NOW() - INTERVAL` statement. Only one concurrent caller can win this; a second concurrent run for the same patient gets `claimed=False` and skips instead of double-dispatching. This is the real gate.

**Triggers that never hit the cooldown gate:** `nutrition_skip`, `crisis`, `therapy_session`. These always proceed to dispatch, and afterward call `cooldown.record_run` (unconditional stamp, no gating) purely so a *later* gated trigger (e.g. the nightly cron) correctly backs off instead of re-dispatching minutes after an exempt trigger already messaged everyone.

**Open crisis:** If `open_crisis > 0`, the cooldown gate is skipped for **any** trigger.

**Force dispatch:** If `trigger` ∈ `{"manual", "nutrition_skip", "crisis", "therapy_session"}`, the pipeline **continues to DispatchAgent** even when `should_dispatch` is false in `ReasoningOutput`. Otherwise, `should_dispatch` false causes an early return with `messages_dispatched=0` and `skipped_reason="signals within normal range"`.

Note: **`manual` is not cooldown-exempt** — it only affects the force-dispatch branch after reasoning.

**Known trade-off:** a successful claim followed by a total dispatch failure (e.g. every recipient write errors) still consumes the cooldown window — there's no compensating release, since that would reopen the same race the claim closes. Accepted as a reasonable cost for closing a duplicate-dispatch bug.

---

## 7. Data access (`agent/data_access.py`)

Plain functions against the shared connection pool (**`core.db.get_connection_pool()`**, `settings.database_url`) — the same pool `agent/router.py`'s `/coordinate/all` already used. No subprocess, no serialization boundary.

### Reads (ContextAgent)

| Function | Returns (conceptually) |
|------|-------------------------|
| **`get_nutrition_summary`** | Latest weekly wellness plan (within lookback), count of skipped exercise sessions (7d), latest nutrition goal macros. |
| **`get_psychology_state`** | Latest emotion assessment, therapy session count (7d), **unacknowledged** crisis count (`open_crisis`), **`last_completed_session`** (latest ended `psychology_psychologysession`: ids, times, `last_state`, size-capped `session_summary_json`). |
| **`get_care_team`** | Linked doctor (patient–doctor link) and **accepted** caregivers (`documents_patientcaregiverlink.status = 'accepted'`). |

### Write (DispatchAgent)

| Function | Behavior |
|------|----------|
| **`dispatch_update`** | **`caregiver`** → `INSERT` into `carecircle_familyupdate` (`source='agent'`). **`patient`** / **`doctor`** → `INSERT` into `monitoring_healthalert` with `severity='info'`, `status='active'`, `agent_audience` set. |

Cooldown stamping is **not** done here anymore (see §6) — it's a separate, explicit step in `orchestrator.py` via `agent/cooldown.py`, decoupled from the recipient-dispatch loop.

---

## 8. RiskReasonerAgent (`agents/risk_reasoner_agent.py`)

- **Provider:** the LiteLLM proxy through the AI gateway (`llm.achat`, `large` tier); the real provider is set in `litellm_config.yaml`.
- **Model:** the **`LLM_MODEL_LARGE`** alias (default `sanadi-large`).
- **Output:** JSON object parsed into `ReasoningOutput`; malformed JSON falls back to safe defaults (`should_dispatch` inferred from tier if missing).

The **user prompt** includes:

- A **trigger-specific block** (`_TRIGGER_FOCUS`): explicit text for `nutrition_skip`, `cron`, `crisis`, `therapy_session`.
- Unknown triggers (including **`manual`**) use the **same focus text as `cron`** (`_TRIGGER_FOCUS.get(trigger, _TRIGGER_FOCUS["cron"])`).
- `NUTRITION_AND_ACTIVITY` and `PSYCHOLOGY` JSON dumps.
- Care-team presence flags.

The **system prompt** restricts scope to nutrition/activity + psychology and forbids inventing screening or risk-stratification data.

---

## 9. DispatchAgent (`agents/dispatch_agent.py`)

**No LLM.** Recipient selection is fixed, deterministic Python — it used to be a second LLM call running a tool-calling loop, but its own system prompt said "do not modify the messages, dispatch them verbatim" and the routing rules were already fully deterministic ("if `caregiver_update` is set and caregivers exist, dispatch once per caregiver..."). That's an if/else over data already in hand, not a judgment call — so it added latency, LLM spend, and a failure mode (the model would occasionally double-emit a tool call for the same caregiver, which is why a duplicate-call dedup step used to exist here) for zero decision-quality benefit.

**Rules (`_build_calls`):** dispatch `patient_nudge` to the patient; one message per caregiver (deduplicated by id) if `caregiver_update` is set and caregivers exist; doctor message if `doctor_summary` is set and a doctor is linked. Messages are sent verbatim — no rewriting.

**Titles (`_title_for`):** trigger-specific (`nutrition_skip` → "Meal Check-in", `therapy_session` → "Therapy Session Summary", `crisis` → "Crisis Support Alert"); otherwise `risk_tier` HIGH/CRITICAL → "Health Alert", else "Care Coordinator Update".

Each call goes through `asyncio.to_thread(data_access.dispatch_update, ...)` sequentially; failures are logged and don't stop the remaining recipients.

---

## 10. External callers (outside FastAPI route)

These invoke coordination **directly or via HTTP** (often `AI_SERVICE_URL` in Django, `http://127.0.0.1:8001` by default), sending the `X-Internal-Key` header (see §4):

| Source | Trigger | Notes |
|--------|---------|--------|
| `django_app/nutrition/views.py` | `nutrition_skip` | After PATCH transitions meal/exercise to `skipped`; enqueues the Celery task `monitoring.coordinate_patient` on commit, which POSTs `…/agent/coordinate`. |
| `fastapi_ai/psychology/repositories.py` | `crisis` | After crisis persistence; FastAPI publishes `monitoring.coordinate_patient` through `core/jobs.enqueue`. |
| `fastapi_ai/psychology/service.py` → `spawn_therapy_session_coordination` in `repositories.py` | `therapy_session` | After session end persistence; FastAPI publishes `monitoring.coordinate_patient` through `core/jobs.enqueue`. |

**Batch / cron:**

- Celery beat runs `monitoring.coordinate_all` nightly (`CELERY_BEAT_SCHEDULE`), and the management command `run_coordination_agent` runs the same `run_coordinate_all`: **`POST …/agent/coordinate/all`** with JSON `{"trigger": "cron"}` or `{"trigger": "manual"}`.

**Durability:** the triggers (`crisis`, `therapy_session`, `nutrition_skip`) are Celery tasks with retries (`acks_late`, so a crash redelivers them) and the nightly run is scheduled by beat. Redis is not persistent, so a Redis restart can still drop a queued trigger.

---

## 11. Configuration (environment)

Per-agent defaults are summarized in **§2**. Source of truth for defaults: `backend/fastapi_ai/core/config.py`.

Relevant FastAPI / agent settings:

- **`LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL_*`** — the AI gateway settings (proxy URL, key, aliases); RiskReasonerAgent uses the `large` alias.
- **`database_url`** — `agent/data_access.py`, `agent/cooldown.py`, `/coordinate/all` patient discovery; Django ORM.
- **`AI_SERVICE_URL`** — used by Django to reach FastAPI.
- **`INTERNAL_API_KEY`** — shared secret Django sends as `X-Internal-Key` on every call into this router (see `core/internal_auth.py`).

---

## 12. File map

| Path | Responsibility |
|------|----------------|
| `fastapi_ai/agent/orchestrator.py` | Coordination loop, cooldown guard + claim |
| `fastapi_ai/agent/router.py` | REST endpoints (internal-key gated), batch query + error aggregation |
| `fastapi_ai/agent/schemas.py` | Pydantic request/response and inter-agent models |
| `fastapi_ai/agent/data_access.py` | DB reads/writes against the shared pool (no subprocess) |
| `fastapi_ai/agent/cooldown.py` | Cooldown read + atomic claim, backed by `monitoring_agentcoordinationrun` |
| `fastapi_ai/agent/agents/context_agent.py` | Parallel DB reads → `PatientContext` |
| `fastapi_ai/agent/agents/risk_reasoner_agent.py` | JSON reasoning via the LLM gateway (alias `sanadi-large`) |
| `fastapi_ai/agent/agents/dispatch_agent.py` | Deterministic recipient routing → `data_access.dispatch_update` |
| `fastapi_ai/main.py` | `include_router(..., prefix="/agent")` |
| `django_app/monitoring/models.py` | `AgentCoordinationRun` (Django owns the migration; FastAPI writes it directly) |

---

## 13. Operational notes

- **One LLM call per successful full run** (RiskReasonerAgent only; DispatchAgent is plain Python).
- **No subprocess, no MCP:** all DB access runs in-process via the shared pool, wrapped in `asyncio.to_thread` since `core.db`'s pool is synchronous.
- **Caregiver duplicates:** impossible by construction now — DispatchAgent builds one call per unique caregiver id straight from `care_team` data (defensively deduplicated by id), no model in the loop to double-emit one.
- **Single-patient errors:** `POST /coordinate` returns **500** with detail on failure; batch mode records errors in `CoordinateAllResponse.errors`.
- **Trigger durability** — see §10.

For wider backend split (Django vs FastAPI), see `backend/ARCHITECTURE.md` at the repo level.
