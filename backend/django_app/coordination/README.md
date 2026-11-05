# Care coordination

Rules decide, the model writes. Detectors turn patient data into signals, `policy.py` decides what to send and to whom, and FastAPI `POST /agent/compose` writes the wording (see [agent_architecture.md](../../fastapi_ai/agent/agent_architecture.md)). Fixed templates replace it when it fails.

## Flow

```
crisis saved (FastAPI psychology) ──┐
risk assessment saved (FastAPI)  ───┼──► coordination.evaluate(patient_id, reason="event")
beat every 5 min ─► coordination.urgent_sweep ─► coordination.evaluate(patient_id, reason="event") for unsent crisis/review work
beat 08:00 ─► coordination.digest_all ─► one task per patient ─► coordination.evaluate(patient_id, reason="digest")

coordination.evaluate (Django worker)
  1. detect   → upsert CoordinationSignal rows (unique per patient, kind, key)
  2. select   → unsent signals: event = urgent only; digest = urgent + notable
  3. compose  → POST /agent/compose ── failure → templates
  4. commit   → one transaction: lock signals, write messages (+ CrisisEscalation), set sent_at, finish the run
```

An event run never sends notable signals; they wait for the digest. A digest run also sends any urgent signal an earlier event run failed to send.

Messages go to the existing screens: `HealthAlert` for patient and doctor, `FamilyUpdate` (`source='agent'`) for caregivers. A crisis or a review request also opens one `CrisisEscalation` (the doctor's case, see below). Every run leaves a `CoordinationRun` row (read-only in Django admin).

Each message batch also writes `notifications.EmailNotification` rows in the same transaction (a title only, no details); `notifications.send_pending` sends them after commit.

## Signals

Detectors are in `detectors.py` and only read the last `LOOKBACK_DAYS` (7). All constants are in `policy.py`.

| Kind | Fires when | Level | Patient | Caregiver | Doctor |
|---|---|---|---|---|---|
| `crisis` | each unacknowledged `PsychologyCrisisEvent` | urgent | yes | distress level | yes, plus `CrisisEscalation` |
| `review_requested` | each summary-raised therapy lock (`PsychologyProfile.physician_review_requested_at`, the key) | urgent | yes | no | yes, plus `CrisisEscalation` |
| `risk_critical` | a risk assessment's tier is critical, the one before it was not | urgent | yes | general only | score, drivers |
| `risk_up` | a risk assessment's tier is high, the one before it was low or moderate | notable | yes | no | yes |
| `lab_out_of_range` | each new out-of-range lab result | notable | yes | no | value, range |
| `adherence_drop` | 3 or more skipped meals or exercise sessions in 7 days | notable | yes | yes | one line |
| `high_distress` | latest emotion assessment is high or crisis | notable | yes | distress level | yes |
| `therapy_summary` | each ended therapy session with a summary | notable | no | themes (emotion labels) | handoff |
| `glucose_low` | a reading under 54 mg/dL in the last 24 hours, one per local hour | urgent | yes | "very low" only, no number | yes, with the lowest value |
| `glucose_high` | 3 or more readings over 250 and more than 5% of the week's readings over 250, one per ISO week | notable | yes | no | yes, count and percentage |

Caregiver facts never hold scores, glucose values, lab values or therapy content beyond broad themes.

A `glucose_low` message to the patient always contains the fixed low-glucose action line from `templates.py` (follow the care plan, contact the care team); the service appends it to LLM-written text when the model drops it. Facts are fixed when a signal is first detected, so a lower reading arriving later in an hour whose `glucose_low` signal was already sent does not produce a second alert.

A crisis message to the patient always ends with the fixed safety line from `templates.py` ("You are not alone..."). The service appends it to LLM-written text, so it never depends on the model.

When the patient has no linked doctor, a crisis or review message to the patient gets a fixed "no doctor linked" line added.

## Sweep

`coordination.urgent_sweep` runs every 5 minutes and re-enqueues an event run for each patient with unsent crisis, review or low-glucose work (unacknowledged crisis events inside the lookback, any profile whose review request time has no sent signal with no lookback, and any reading under 54 in the last 24 hours whose hour has no sent `glucose_low` signal). Saving such a reading also enqueues an event run at once. It is how work lost between FastAPI and the worker is recovered.

## Cases

A `CrisisEscalation` is the doctor's case: `kind` (`crisis` or `review_requested`), `crisis_event` and the opening `run` (`HealthAlert.run` links the alerts to that run), `closed_by` and `resolution_note`. One case opens per crisis or review signal, and the same send sets `physician_review_required`, so an open case always keeps the patient locked even if a close cleared the lock after FastAPI set it. A review request is identified by its request time alone, not by the lock. Doctors list and update them at `GET /api/v1/clinical/cases` and `PATCH /api/v1/clinical/cases/{id}` (`in_review`, or `closed` with a required note).

Closing runs in one transaction under a per-patient lock: it acknowledges the crisis event, resolves the run's alerts when no sibling case from that run is open, and clears `physician_review_required` when the patient has no open case left. This is the only way the therapy lock is lifted. A patient with no linked doctor is unlocked in Django admin (filter by unassigned physician) with the "Close selected cases" action, which runs the same close; the close fields are read-only there.

## Run the digest

Needs Redis and a Celery worker (see the root `AGENTS.md` commands).

```
cd backend/django_app
../.venv/Scripts/python.exe manage.py run_care_digest              # every active patient
../.venv/Scripts/python.exe manage.py run_care_digest --patient 42 # one patient
```

Both enqueue digest runs and return at once. Beat runs the same thing daily at 08:00 (`TIME_ZONE`) as `care-digest-daily`.

## Sent once

Compose runs outside any transaction. The commit then locks the chosen signals with `select_for_update()` and checks `sent_at` is still null on all of them.

- All unsent: write the messages, set `sent_at`, finish the run as `sent`.
- Any already sent: write nothing, finish as `superseded`, and retry the task after 60 s, up to 3 times.

A redelivered task (`acks_late`) therefore finds nothing unsent, or runs cleanly. There is no cooldown. A patient with no unsent signals costs no LLM call.
