# Care coordination

Rules decide, the model writes. Detectors turn patient data into signals, `policy.py` decides what to send and to whom, and FastAPI `POST /agent/compose` writes the wording (see [agent_architecture.md](../../fastapi_ai/agent/agent_architecture.md)). Fixed templates replace it when it fails.

## Flow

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

An event run never sends notable signals; they wait for the digest. A digest run also sends any urgent signal an earlier event run failed to send.

Messages go to the existing screens: `HealthAlert` for patient and doctor, `FamilyUpdate` (`source='agent'`) for caregivers. A crisis also opens one `CrisisEscalation`. Every run leaves a `CoordinationRun` row (read-only in Django admin).

## Signals

Detectors are in `detectors.py` and only read the last `LOOKBACK_DAYS` (7). All constants are in `policy.py`.

| Kind | Fires when | Level | Patient | Caregiver | Doctor |
|---|---|---|---|---|---|
| `crisis` | each unacknowledged `PsychologyCrisisEvent` | urgent | yes | distress level | yes, plus `CrisisEscalation` |
| `risk_critical` | a risk assessment's tier is critical, the one before it was not | urgent | yes | general only | score, drivers |
| `risk_up` | a risk assessment's tier is high, the one before it was low or moderate | notable | yes | no | yes |
| `lab_out_of_range` | each new out-of-range lab result | notable | yes | no | value, range |
| `adherence_drop` | 3 or more skipped meals or exercise sessions in 7 days | notable | yes | yes | one line |
| `high_distress` | latest emotion assessment is high or crisis | notable | yes | distress level | yes |
| `therapy_summary` | each ended therapy session with a summary | notable | no | themes (emotion labels) | handoff |

Caregiver facts never hold scores, lab values or therapy content beyond broad themes.

A crisis message to the patient always ends with the fixed safety line from `templates.py` ("You are not alone..."). The service appends it to LLM-written text, so it never depends on the model.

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
