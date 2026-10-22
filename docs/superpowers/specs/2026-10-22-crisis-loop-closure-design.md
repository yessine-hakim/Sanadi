# Crisis loop closure: doctors close cases, closing lifts the therapy lock

Date: 2026-10-22 · Status: approved design, not implemented

Sub-project A of the gap fixes (A crisis loop closure, B notifications, C consent and disclaimer, D account basics, E glucose log; in that order). Builds on the care-coordination redesign ([spec](2026-10-21-care-coordination-redesign-design.md)).

## Goal

A crisis already reaches every linked doctor as a critical `HealthAlert` and opens a `CrisisEscalation`. Nobody can act on it: the escalation cannot be closed outside Django admin, the "critical cases" card is a bare number, and the patient stays locked out of AI therapy forever. This sub-project makes the escalation a case a doctor can see, claim and close, and makes closing it the one way the lock is lifted.

**Success criteria**
- Every therapy lock has an open case a doctor (or, with no linked doctor, an admin) can see.
- A linked doctor can move a case to `in_review` and close it with a note from the clinical page.
- Closing a patient's last open case lifts the lock; the patient can start a session again.
- The "critical cases" count drops when a case closes.
- An urgent signal is sent within about 5 minutes even when its Celery message is lost.
- Caregivers can no longer acknowledge crisis events.

## Decisions (from the owner)

- **Scope: crises only.** Doctors act on crisis and review-requested cases, not on every `HealthAlert`. Rejected: acknowledge and resolve for all alerts.
- **No linked doctor: admins see it.** The case opens with no physician; Django admin filters for it; the patient is told to link a doctor. Rejected: an "any doctor" pool (new access relationship, privacy cost); accepting the gap.
- **Keep the lock; closing the case lifts it.** A lock raised by the session-summary model also opens a case. Caregivers lose crisis acknowledgement. Rejected: dropping the summary-raised lock; removing the lock.
- **Django owns the case lifecycle.** FastAPI only raises the lock and enqueues a run. Rejected: the doctor calling FastAPI `clear-gate` and `crisis/ack` with Django mirroring (state split across services).

## Assumptions (not asked; confirm in review)

- Any linked doctor may act on a case, not only the assigned `physician`. They all see the alerts already.
- `review_requested` signals go to patient and doctor, not caregivers: a model-raised review is more private than a crisis.
- The sweep runs every 5 minutes.
- The resolution note is required to close, at most 2000 characters after trimming. `in_review` takes no note.
- The therapy screen did not show `block_reason` when `start_session` refused; it now shows a review notice.

## Current state (2026-10-22)

- A crisis: FastAPI `PsqlCrisisStore.add` writes `PsychologyCrisisEvent`, sets `PsychologyProfile.physician_review_required`, and enqueues `coordination.evaluate(patient, "event")`. Coordination sends critical `HealthAlert`s (patient, doctor), `FamilyUpdate`s (caregivers) and opens one `CrisisEscalation` per crisis signal with `physician` = first linked doctor.
- `start_session` refuses while `physician_review_required` is true (`fastapi_ai/psychology/service.py`).
- Only `POST /psychology/physician/clear-gate` (doctor) clears the lock; `clearPhysicianSessionGate` in `frontend/lib/psychology-api.ts` is never called.
- `session_memory.py` also sets the lock when consolidation returns `requires_physician_review`. No event, no case, no message.
- `POST /psychology/crisis/ack` allows doctor and caregiver. An acknowledged event is skipped by `detect_crisis`, so an early caregiver ack suppresses the escalation. `acknowledgeCrisisEvent` is never called.
- `ClinicalSummaryView` counts open and in-review `CrisisEscalation`s; nothing lists them.
- A lost Celery message or a failed run waits for the 08:00 digest.

## Design

### Data model

`clinical.CrisisEscalation` (one migration):

| Field | Type | Notes |
|---|---|---|
| `kind` | char, `crisis` \| `review_requested` | default `crisis` (existing rows) |
| `crisis_event` | one-to-one `psychology.PsychologyCrisisEvent`, null, `SET_NULL` | set for crisis cases; unique, so one case per event |
| `run` | FK `coordination.CoordinationRun`, null, `SET_NULL` | the run that opened it |
| `closed_by` | FK user, null, `SET_NULL` | |
| `resolution_note` | text, blank | required to close (API) |

`monitoring.HealthAlert`: `run` FK `coordination.CoordinationRun`, null, `SET_NULL`. Coordination sets it on every alert it writes.

`psychology.PsychologyProfile`: `physician_review_requested_at` datetime, null. FastAPI sets it to now whenever the session summary raises the lock. A data migration sets it to `updated_at` for every profile that is locked today, so existing locked patients get a case.

`coordination.CoordinationSignal.Kind`: add `review_requested` (choices only).

Statuses are unchanged: `open → in_review → closed`; `closed` is final. `physician_review_required` stays the flag FastAPI checks.

### Opening a case

1. **Crisis** (unchanged trigger): event row, lock, `coordination.evaluate(patient, "event")`.
2. **Summary-raised lock** (new): `session_memory.py` sets `physician_review_required = true` and `physician_review_requested_at = now` in one statement, then enqueues `coordination.evaluate(patient, "event")` through `core/jobs.enqueue` (task already in `PUBLISHED_TASKS`).
3. **Detector** `detect_review_requested(patient, since, now)`: if the profile has a `physician_review_requested_at` (the lock is not checked: a close may have cleared it before this runs), return one signal with key `physician_review_requested_at.isoformat()`, no lookback window. Facts: `patient: {}`, `doctor: {"source": "session_summary"}`. The `(patient, kind, key)` unique constraint makes repeats no-ops; a later lock has a new timestamp and opens a new case.
4. **Policy:** `LEVELS["review_requested"] = "urgent"`; audiences patient and doctor. Templates for `("review_requested", "patient")` ("A member of your care team will look at your recent sessions before your next one.") and `("review_requested", "doctor")` ("The session summary asked for a clinician review before this patient's next AI session."). `urgent_title` covers the new kind.
5. **Send:** in the existing transaction, one `CrisisEscalation` per crisis or review signal with `kind`, `crisis_event` (crisis: the event with id = signal key), `run`, and `physician` (first linked doctor or none), then set `physician_review_required = true` on the profile, so an open case always keeps the patient locked. Every `HealthAlert` gets `run`.
6. **No linked doctor:** when the urgent batch has a crisis or review signal and `doctor is None`, append `templates.TEXT[("no_doctor", "patient")]` ("You don't have a doctor linked yet. Link one in Care Circle so someone can follow up.") to the patient text, with the same "the model may drop it" guard as the safety line. Django admin for `CrisisEscalation` gets `list_filter = ("status", "kind", ("physician", EmptyFieldListFilter))` and `list_display` with patient, kind, status, physician, created_at.

### Backstop sweep

`coordination.urgent_sweep` (shared task, beat every 5 minutes, `crontab(minute="*/5")`) enqueues `evaluate_task.delay(pk, "event")` for each patient with either:
- a `PsychologyCrisisEvent` with `acknowledged_at` null, `created_at >= now - LOOKBACK_DAYS`, and no `CoordinationSignal(kind="crisis", key=str(event.id), sent_at not null)`; or
- a profile with `physician_review_requested_at` set (lock not checked, no lookback), and no sent `review_requested` signal with that key.

Evaluate is idempotent, so a duplicate enqueue sends nothing. No AI, DB only.

### Closing a case

`PATCH /api/v1/clinical/cases/<id>` with `status = "closed"` runs in one transaction with the case row locked (`select_for_update`):
1. Case: `status = closed`, `closed_at = now`, `closed_by = user`, `resolution_note = note`.
2. If `crisis_event` is set and its `acknowledged_at` is null, set it to now.
3. If `run` is set and no other case with that `run` is open or in review, set that run's `HealthAlert`s with `status = active` to `resolved` with `resolved_at = now`.
4. If the patient has no open or in-review case left of either kind, set `physician_review_required = false`.

Any failure rolls the whole close back. Old rows (no event, no run) skip steps 2 and 3.

`status = "in_review"` from `open` only changes the status.

### Removed

- FastAPI `POST /psychology/crisis/ack` and `POST /psychology/physician/clear-gate`, with their request schemas, service methods and repository functions (`acknowledge_crisis_event`, `clear_physician_review_required`).
- Frontend `acknowledgeCrisisEvent` and `clearPhysicianSessionGate`.
- FastAPI `GET /psychology/crisis/events` and `listCrisisEvents` stay (read-only, still unused).

### API

Django `clinical` app, doctors only (other roles 403):

- `GET /api/v1/clinical/cases`: open and in-review cases for `_assigned_patient_ids(user)` (scope access audited, as the summary view does), newest first, at most 100. Item: `id, patient_id, patient_name, kind, status, summary, physician_name | null, created_at`.
- `PATCH /api/v1/clinical/cases/<id>`: body `{status: "in_review" | "closed", note?: string}`. Access through `can_access_patient_documents(user, case.patient_id)` (allowed and denied both audited).

| Condition | Response |
|---|---|
| case does not exist | 404 |
| no access to the patient | 403 |
| status not `in_review` or `closed`, or `in_review` from `in_review` | 400 |
| `closed` with no note, or note over 2000 characters after trimming | 400 |
| case already closed | 409 |
| success | 200, the updated item |

Both get declared serializers and entries in `core/api_schema.py` `ALLOWED_OPERATIONS`; `make api-schema` regenerates both schemas (the FastAPI one changes because two routes go).

### Doctor screen

An "Open cases" panel on `frontend/app/[locale]/dashboard/clinical/page.tsx`, under the stat cards:
- Row: patient name, kind badge ("Crisis" or "Review requested"), status, summary, created time, "Unassigned" when `physician_name` is null.
- Actions: "Mark in review" (open only) and "Close…", which opens an inline note field with Confirm and Cancel. No browser dialogs. Confirm is disabled while the note is empty.
- Data through new hooks in `frontend/lib/queries/clinical.ts`: `useClinicalCases()` and `useUpdateClinicalCase()`, over a typed `clinical` API module. Query keys follow `keys.ts`. A successful update invalidates the cases list.
- The rest of the page keeps its `useEffect` loader. The panel takes an `onChanged` prop; the page passes a function that reloads the summary, so the critical count drops after a close.
- Strings in `messages/*.json` under `clinical`.

Patient side: `start_session` returns `block_reason`, and the therapy screen shows a review notice when a locked patient starts a session. The next start after the last case closes is allowed.

## Error handling

- FastAPI enqueue failure after raising the lock: logged, never a 500 (`core/jobs.enqueue`); the sweep picks it up.
- Two doctors closing at once: the row lock serialises them; the second gets 409 and the side effects run once.
- A failure while clearing the lock rolls the close back; a closed case never leaves a locked patient.
- The no-doctor line and the safety line are both appended by Django after composing, so an LLM failure or omission cannot drop them.

## Testing

Test-first. Never against the dev database.

- **Django `clinical`:** list scoping, audit rows, 403 for patient and caregiver; update transitions and every row of the response table; denials audited; close side effects: event acknowledged, only that run's alerts resolved, alerts kept while a sibling case from the same run is open, lock cleared only when the patient's last case closes; old rows close cleanly.
- **Django `coordination`:** `detect_review_requested` key and idempotency, a new request time opens a new case; send sets `kind`, `crisis_event`, `run`, `physician` on cases and `run` on alerts; no-doctor line appended for crisis and review, not for other urgent kinds; sweep enqueues only patients with unsent urgent items; beat entry present.
- **Django `psychology`:** the data migration sets `physician_review_requested_at` on locked profiles only.
- **FastAPI:** summary-raised lock sets the timestamp and enqueues `coordination.evaluate`; the two removed routes return 404.
- **Contract:** the SQL schema test covers the new `physician_review_requested_at` statement; the task-name contract still passes.
- **Frontend (Vitest):** hooks (keys, invalidation); panel (actions per status, note required, inline confirm, "Unassigned", `onChanged` called after a successful update).
- **Manual:** one local loop: crisis message → case in the panel → in review → close with note → critical count drops → patient starts a session.

## Out of scope

- Messages outside the app (sub-project B).
- Acknowledging or resolving non-crisis `HealthAlert`s.
- Migrating the rest of the clinical page to TanStack Query.
- A patient-facing view of their cases.
