# Care-coordination agent redesign: rules decide, the model writes

Date: 2026-10-21 · Status: approved design, not implemented
Replaces the pipeline described in `backend/fastapi_ai/agent/agent_architecture.md` (which this work rewrites).

## Goal

The agent keeps its purpose: notice when a patient may need support and tell the patient, their caregivers and their doctor what each of them needs to know. It changes how it decides and how often it speaks:

- Tested detectors turn patient data into **signals**; fixed rules decide whether, to whom and how urgently to send. The LLM only writes the wording, and fixed templates replace it when it fails.
- It sees the diabetes signals that exist today (risk assessments, out-of-range lab results), not only nutrition and psychology.
- Urgent signals go out at once; everything else arrives as one daily message per role per patient.
- Every table is written by the app that owns it (Django), and every run is recorded.

**Success criteria**
- A crisis always opens one `CrisisEscalation` and messages the patient, caregivers and doctor at once, also when the LLM is down.
- No signal is ever sent twice, under Celery redelivery or concurrent runs.
- A patient with no new signals receives nothing and costs no LLM call.
- Caregivers never receive risk scores, lab values or therapy content beyond broad themes.
- FastAPI writes no Django table for this feature; `fastapi_ai/agent/` holds only the compose endpoint.
- Every run leaves a `CoordinationRun` row saying what was sent, why, and whether the LLM or a template wrote it.

## Decisions (from the owner)

- **Rules decide, the model writes.** Rejected: a hybrid where the LLM may escalate beyond the rules; keeping the LLM's `risk_tier`/`should_dispatch` decision.
- **Cadence: urgent now, the rest daily.** Rejected: patient nudged per signal with daily digests for others; everything real time with rate limits.
- **Delivery: current screens.** Patient and doctor messages stay `HealthAlert` rows (with `agent_audience`), caregiver messages stay `FamilyUpdate` rows (`source='agent'`). Rejected: a new care inbox table and screen.
- **Placement: Django runs it, FastAPI writes the text** (approach A). Rejected: keeping everything in FastAPI with raw SQL (B); FastAPI deciding and Django writing (C).
- **Skipped meals and exercise** no longer trigger a run each; they feed an adherence signal in the daily digest.
- **No MCP.** The model calls no tools; Django gathers the facts.

## Assumptions (not asked; confirm in review)

- Digest time is 08:00 in Django's `TIME_ZONE`, the same clock Celery beat uses.
- Messages are written in English, as today.
- Run and signal rows are kept forever (demo project).
- `digest_all` fans out one task per patient account. Most are DB-only no-ops; fine at demo scale.
- A `distress_level` of `crisis` on an `EmotionAssessment` counts as `high_distress` (notable). The urgent crisis path is the `PsychologyCrisisEvent` row, which the therapy chat writes.

## Current state (2026-10-21)

- `fastapi_ai/agent/`: an orchestrator runs ContextAgent (three raw-SQL reads), a cooldown check, RiskReasonerAgent (one `llm.achat("large")` call that sets `risk_tier`, `should_dispatch` and drafts three messages), an atomic cooldown claim, and DispatchAgent (if/else that inserts `monitoring_healthalert` and `carecircle_familyupdate` rows with raw SQL).
- Triggers: a skipped meal or exercise session (`nutrition/views.py`), a crisis and a finished therapy session (FastAPI `psychology/`), all via the Celery task `monitoring.coordinate_patient`; a nightly beat task `monitoring.coordinate_all` that POSTs `/agent/coordinate/all`, which loops over every patient with an active `HealthAlert` from the last 24 h in one HTTP call (780 s timeout).
- Problems this design removes:
  - The nightly run selects patients by active alerts, and the agent's own messages are active alerts, so it re-selects patients it just messaged; it also selects by clinical alerts the model cannot see.
  - `crisis`, `therapy_session` and `nutrition_skip` bypass the cooldown, so an `acks_late` redelivery sends every message again.
  - One timeout in the nightly HTTP call cannot be retried and leaves the remaining patients unprocessed.
  - FastAPI writes three Django tables with raw SQL (listed as debt in `backend/ARCHITECTURE.md`).
  - Nothing records what was sent or why; `key_signals` and the tier are discarded.
  - Per-trigger rules live in four files; a meal skip triggers a run, but the context counts only exercise skips.
  - A crisis becomes an `info` alert; nothing in the product creates the `CrisisEscalation` rows the doctor dashboard counts.
- Data that does **not** exist yet: glucose readings over time (only a single profile value) and medication adherence (no dose log). Capturing them is a separate feature; this design leaves room for a detector per new source.

## Scope

**In:**
- New Django app `coordination`: models, detectors, policy, templates, Celery tasks, admin, management command.
- FastAPI `POST /agent/compose`, replacing the whole current `agent/` package.
- Trigger rewiring in FastAPI (crisis, risk assessment) and removal of the skip and therapy-session triggers.
- Removal of `monitoring.AgentCoordinationRun`, `monitoring/tasks.py`'s coordination tasks and `run_coordination_agent`.
- Docs: `agent_architecture.md` rewritten, `backend/ARCHITECTURE.md` and `AGENTS.md` updated; API schemas regenerated.

**Out:**
- Glucose logging and medication-adherence tracking.
- A care inbox screen, read receipts, push or email delivery.
- Exposing run history to patients or doctors in the UI (Django admin only for now).
- Translating messages.

## Design

### 1. Flow

```
crisis saved (FastAPI psychology) ──┐
risk assessment saved (FastAPI)  ───┼──► coordination.evaluate(patient_id, reason="event")
beat 08:00 ─► coordination.digest_all ─► one task per patient ─► coordination.evaluate(patient_id, reason="digest")

coordination.evaluate (Django worker)
  1. detect   → upsert CoordinationSignal rows (unique per patient, kind, key)
  2. select   → unsent signals: event = urgent only; digest = urgent + notable
  3. compose  → POST /agent/compose ── failure → templates
  4. commit   → one transaction: lock signals, write messages (+ CrisisEscalation), set sent_at, finish the run
```

An event run never sends notable signals; they wait for the digest. A digest run also sends any urgent signal an earlier event run failed to send, as a separate urgent message.

### 2. Signals

Detectors are plain functions in `coordination/detectors.py`, one per kind, each reading through the ORM and returning signals with role-scoped facts. A detector only considers data from the last 7 days (`LOOKBACK_DAYS`), so the first deploy does not message about old history.

| Kind | Source | Fires when | Level | Key | Patient | Caregiver | Doctor |
|---|---|---|---|---|---|---|---|
| `crisis` | `PsychologyCrisisEvent`, `acknowledged_at` null | each event | urgent | crisis event id | ✓ | ✓ | ✓ + `CrisisEscalation` |
| `risk_critical` | `RiskAssessment` | latest tier is critical, the one before was not (none counts as low) | urgent | assessment id | ✓ | ✓ general | ✓ score, drivers |
| `risk_up` | `RiskAssessment` | latest tier rose from low to high | notable | assessment id | ✓ | – | ✓ |
| `lab_out_of_range` | `PatientLabResult.is_out_of_range` | each new out-of-range result | notable | lab result id | ✓ | – | ✓ value, range |
| `adherence_drop` | skipped `Meal` + `ExerciseSession` | `SKIP_THRESHOLD` (3) or more skips in 7 days | notable | ISO year-week | ✓ | ✓ | ✓ one line |
| `high_distress` | `EmotionAssessment.distress_level` high or crisis | latest assessment | notable | assessment id | ✓ | ✓ themes | ✓ |
| `therapy_summary` | ended `PsychologySession` with `session_summary_json` | each session | notable | session id | – | ✓ themes | ✓ handoff |

### 3. Policy

`coordination/policy.py` holds every rule and constant: levels, audiences per kind, `LOOKBACK_DAYS`, `SKIP_THRESHOLD`, message titles and severities.

- Facts are split per role when the signal is detected (`facts = {"patient": {...}, "caregiver": {...}, "doctor": {...}}`); a role missing from the audience gets no key. Compose receives only the facts for each role.
- No linked doctor or no accepted caregiver: that role's message is skipped. A crisis still opens a `CrisisEscalation` with `physician` null.
- Storage:

  | Run | Patient, doctor | Caregiver | Severity | Title |
  |---|---|---|---|---|
  | urgent | `HealthAlert`, `agent_audience` set | `FamilyUpdate`, `source='agent'` | `critical` | per kind, e.g. "Urgent: crisis support", "Urgent: risk is now critical" |
  | digest | same | same | `info` | "Daily care summary" |

- `CrisisEscalation`: one per `crisis` signal, `status=open`, `physician` = linked doctor, `summary` = the doctor's text.

### 4. Data

New app `coordination` (Django owns the migrations):

- `CoordinationSignal`: `patient` FK, `kind` (choices), `level` (urgent/notable), `facts` JSON, `key` (string), `detected_at`, `sent_at` (null until sent), `run` FK (null until sent). Unique on (`patient`, `kind`, `key`). Re-detection is `get_or_create`, never an update of a sent row.
- `CoordinationRun`: `patient` FK, `reason` (event/digest), `started_at`, `finished_at`, `status` (`sent`, `nothing_to_send`, `superseded`, `failed`), `composed_by` (llm/template/null), `messages_sent`, `error` (short text, never a raw exception repr). Registered read-only in Django admin.
- Removed: `monitoring.AgentCoordinationRun` (migration drops `monitoring_agentcoordinationrun`).
- Unchanged: `HealthAlert`, `FamilyUpdate`, `CrisisEscalation` schemas.

### 5. Sending once

1. Detect and upsert signals; select the unsent ones for this reason. None: finish the run as `nothing_to_send`, no HTTP call.
2. Compose outside any transaction (the LLM call is slow).
3. In one `transaction.atomic()`: `select_for_update()` the selected signals by id and check `sent_at` is still null on all of them.
   - All unsent: write the messages and any `CrisisEscalation`, set `sent_at` and `run`, finish the run as `sent`.
   - Any already sent (another run won): write nothing, finish as `superseded`, and `retry` the task once after 60 s so leftovers are picked up.
4. A crash before the commit is redelivered (`acks_late`) and runs cleanly; a crash after it finds nothing unsent.

The task is idempotent by construction, which is what `AGENTS.md` requires. There is no cooldown.

### 6. Compose endpoint (FastAPI)

`POST /agent/compose`, `X-Internal-Key` (`core/internal_auth.py`), no database access.

- Request: `patient_id`, `urgency` (`urgent`/`digest`), and `roles`: for each of `patient`, `caregiver`, `doctor` either null or a list of `{kind, facts}`.
- Response: `{patient, caregiver, doctor}`, each a string or null; a string for exactly the roles requested.
- One `llm.achat("large", ..., response_format={"type": "json_object"}, temperature=0.3, feature="care_compose")`. `user_id=None` for urgent (the daily cap must not block escalation), the patient id for digest.
- The prompt states per-role tone and length, "use only the facts given", "do not diagnose or invent values", and "caregiver text speaks only of themes".
- Validation: every requested role gets a non-empty string of at most 1,200 characters, else 502. Gateway failures surface as the existing `AIUnavailable` 503 / quota 429.
- Django calls it with a 30 s timeout (urgent) or 60 s (digest). Any non-200 or timeout: templates for all roles, `composed_by=template`, no Celery retry.

Templates (`coordination/templates.py`) are plain strings per kind and role, joined into one message per role.

### 7. Triggers and wiring

- FastAPI `core/jobs.py`: `COORDINATION_EVALUATE = "coordination.evaluate"` replaces `COORDINATE_PATIENT` in `PUBLISHED_TASKS`; called as `enqueue(COORDINATION_EVALUATE, patient_id, "event")`.
- Publishers: `PsqlCrisisStore.add` (crisis) and the `RiskAssessment` insert in `monitoring/services/persistence.py`.
- Removed publishers: `spawn_therapy_session_coordination` and its callers in `psychology/session_memory.py`; `_maybe_trigger_agent_on_skip` in `nutrition/views.py`.
- Beat: `coordinate-all-nightly` becomes `care-digest-daily` (`coordination.digest_all`, `crontab(hour=8, minute=0)`).
- `run_coordination_agent` becomes `run_care_digest [--patient ID]` (all patients, or one, enqueued as digest runs).
- Audit: runs are a system actor, so no `AuditEvent` rows, as the audit rules already state.

### 8. Removed from FastAPI

`agent/orchestrator.py`, `agent/data_access.py`, `agent/cooldown.py`, `agent/agents/`, the `/coordinate` and `/coordinate/all` routes and their schemas. `agent/` keeps `router.py` (compose only), `schemas.py`, `compose.py` and a rewritten `agent_architecture.md`.

## Error handling and testing

**Errors**
- LLM or FastAPI down: templates; the run records `composed_by=template`. A crisis is never delayed by retries.
- A detector raising: the run is `failed` with a short error, other patients are unaffected (one task each). Celery retries only transient errors (`core.ai_tasks.retry_or_fail`).
- Broker down when publishing: logged, as today (`enqueue_after_commit` in Django, `core/jobs.enqueue` in FastAPI). The next digest still catches every signal, because detection reads the data, not the event.

**Tests**
- Django (`coordination/tests/`):
  - Each detector: fires, does not fire, respects the 7-day window, uses the right key, and splits facts per role.
  - Policy: an event run selects urgent only, a digest selects both; caregiver facts never contain scores, lab values or summaries.
  - `evaluate`: two runs send one set of messages; a forced conflict ends `superseded` and retries; a crisis opens exactly one escalation with compose down; compose failure falls back to templates; no signals means no HTTP call.
  - `digest_all` enqueues one task per patient.
- FastAPI: `compose` returns only the requested roles; urgent passes `user_id=None`; malformed or over-long output returns 502. `test_event_loop.py` and `test_alert_agent_gateway.py` drop their references to the removed modules.
- Contract: `test_task_names.py` sees `coordination.evaluate` in the worker registry; the SQL contract test loses the removed statements.

## Risks

- **Fewer immediate messages.** Patients lose the instant nudge after a skip; the digest replaces it. One policy rule can restore a same-day nudge if wanted.
- **Template tone.** Fallback text is plainer than the LLM's; acceptable because it only appears on failure.
- **Retry after `superseded`.** Two concurrent runs for one patient are rare (an event during the digest); the loser's one retry covers leftovers.
- **Risk-assessment volume.** If fusion refreshes run often, each publishes an event run; runs with nothing urgent end as `nothing_to_send` with no LLM call.

## Open items for the plan

- Exact template wording per kind and role.
- Whether `CoordinationRun` should keep the composed text per role (useful for review; adds storage).
- Order of removal so CI stays green: add the `coordination` app and compose endpoint, switch publishers, then delete the old agent and `AgentCoordinationRun`.
