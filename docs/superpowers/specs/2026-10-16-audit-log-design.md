# Audit log of patient-data access (phase 5c)

Date: 2026-10-16 · Status: implemented (phase 5c)
Sub-project **5c** of phase 5 of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md). The earlier [brainstorm notes](2026-10-15-data-and-security-hardening-brainstorm.md) stay as history; 5a (pgvector) and 5b (asymmetric JWT) are separate later specs.

## Goal

A patient can see who accessed their data and when, and an admin can inspect every access and every denied attempt. The record is written from the two places where the platform already decides patient access, so new endpoints are covered without extra work.

**Success criteria**
- Every read or change of a patient's data by a doctor, caregiver or admin, and every denied attempt by anyone, writes an `AuditEvent` row, from both Django and FastAPI.
- A patient's own access to their own data writes nothing.
- A patient sees their own events in a "Who accessed my data" card on the Care Circle page.
- Admins can browse all events in the Django admin, read-only.
- The log is append-only: nothing in the app updates or deletes a row.
- A failing audit write never blocks the request.

## Decisions (from the owner)

- **What counts as an event:** third-party access (doctor, caregiver, admin) plus every denial. Not a patient's own activity. Rejected: logging everything (the 2-second job polling would flood it); writes and downloads only (cannot answer "who viewed my data").
- **Who can read it:** the patient and admins (Django admin). Doctors and caregivers cannot. Rejected: admins only; patient, linked doctors and admins.
- **Where events are written:** the two existing chokepoints, with the request's method and route carried in a context variable. Rejected: explicit calls in every view (about 56 call sites to keep in sync); middleware on every request carrying a patient id (noisy, misses list endpoints, cannot tell a denial from a success).
- **Failure mode:** fail open. If the audit write fails, log an error and let the request proceed, because blocking a clinician's access to a record because the log is down could cause harm.

## Assumptions (not asked; confirm in review)

- Retention: keep everything (demo project).
- No request id yet: the column is nullable and is filled when phase 2 (observability) adds request ids.
- No coalescing: a doctor's list call writes one row per patient in scope. A 60-second dedupe window is a recorded follow-up.

## Current state (2026-10-16)

- Django: `users/access.py` holds `can_access_patient_documents(actor, patient_pk)` and `resolve_patient_scope(user, raw_patient_id)`. About 34 call sites across `carecircle`, `clinical`, `documents`, `monitoring` and `nutrition` views. It answers "may this actor touch this patient", with no request, action or resource.
- FastAPI: `core/patient_access.py` holds `assert_patient_access(claims, patient_id)`, about 22 call sites in the `clinic`, `extraction`, `nutrition` and `psychology` routers. It mirrors the Django rule; `backend/contract_tests/test_patient_access_parity.py` proves they agree.
- There is no audit table and no request ids. `backend/ARCHITECTURE.md` lists "no event/audit log" as a known gap.
- Frontend: phases 4a and 4b are merged: a typed client generated from OpenAPI, and TanStack Query hooks under `frontend/lib/queries/`. The Care Circle page already has a patient-only `ManageCareTeam` card.

## Scope

**In:**
1. The `audit` Django app, the `AuditEvent` model and migration, a read-only admin.
2. The request-context middleware and the recording helper, wired into `users/access.py`.
3. FastAPI recording from `assert_patient_access`, with a request-context dependency.
4. `GET /api/v1/audit/access` for patients, its OpenAPI schema and the generated types.
5. The `useAccessLog` hook and the Care Circle card.
6. Tests, docs.

**Out:**
- A dedupe or coalescing window (follow-up).
- Request ids (phase 2).
- Logging system actors (Celery tasks, agents, internal-key calls).
- Doctor or caregiver access to the log.
- Retention limits, export, alerting.
- Tamper-proofing beyond "no update path in the app" (for example hash chaining).

## Design

### 1. Data

`audit.AuditEvent`, owned by Django migrations. FastAPI writes to it with raw SQL through its single pool (`core/db.py`); the SQL contract test checks that SQL against the migrated schema.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint, auto | |
| `occurred_at` | timestamptz | database default `STATEMENT_TIMESTAMP()` (Django's `Now()`); FastAPI passes `now()` explicitly |
| `actor_id` | integer | plain integer, no foreign key, so the log outlives the user |
| `actor_role` | varchar(16) | snapshot of the role at the time |
| `patient_id` | integer, null | the patient whose data was touched or requested |
| `action` | varchar(16) | `view`, `change`, `delete` or `download`, derived from the HTTP method and route |
| `resource` | varchar(64) | the route name, for example `documents-detail` |
| `outcome` | varchar(8) | `allowed` or `denied` |
| `request_id` | varchar(64), null | filled by phase 2 |

Indexes: `(patient_id, occurred_at)` and `(actor_id, occurred_at)`.

Append-only: the model has no update or delete code path, and the admin registration removes add, change and delete permissions.

### 2. Where events are written

- **Django.**
  - A small middleware stores the method and route name for the current request in a `contextvars` variable.
  - `audit.recording.record_access(actor, patient_id, outcome)` reads that variable and writes the row. With no request context (a Celery task, a management command) it does nothing.
  - `can_access_patient_documents` calls it when the actor is not the patient (an allowed third party) and on every denial, including a patient reaching for another patient.
  - `resolve_patient_scope` with no explicit patient writes one `allowed` row per patient in a doctor's or caregiver's scope; with an explicit patient it goes through `can_access_patient_documents`.
  - Views that read the doctor's whole scope directly (the four clinical views through `_assigned_patient_ids`, and `DashboardOverviewView`) call `record_scope_access` with the same one-row-per-patient behaviour.
- **FastAPI.**
  - A pure-ASGI middleware stores the request scope (method and, once routed, the route) in a context variable. It covers http and websocket scopes; a websocket has no method, so it reads as `view`.
  - `assert_patient_access` inserts the same row (raw SQL, plain `def`, per the event-loop rule) under the same conditions.
- **Action mapping.** One small function maps (method, route name) to `view`, `change`, `delete` or `download`: GET is `view`, POST, PUT and PATCH are `change`, DELETE is `delete`, and routes named `*-download` are `download`. It exists once in each backend, and the existing parity test is extended to cover the mapping table.
- **Fail open.** Both writers catch every exception, log it at error level without the patient data, and return. The request continues.
- **Service tokens.** Document processing mints a token with role `patient`; it counts as the patient's own access and writes nothing.

### 3. Reading the log

- **API.** `GET /api/v1/audit/access` is for patients only; other roles get 403.
  - It returns the events where `patient_id` is the caller, newest first, paginated (`page`, `page_size` capped at 50).
  - Each item has `occurred_at`, `actor_name`, `actor_role`, `action`, `resource_label`, `outcome`.
  - Names and labels are resolved at read time; the table stores only ids and codes.
  - Reading the log is not itself logged.
  - It goes on the 4a allowlist with a documenting serializer and a conformance test, and `make api-schema` regenerates the types.
- **Frontend.** `frontend/lib/queries/audit.ts` with `useAccessLog(patientId)`; the key includes the patient id. A "Who accessed my data" card on the Care Circle page, shown to patients next to `ManageCareTeam`: a table of when, who, what and outcome, with denied attempts highlighted, and a "Load more" button.
- **Admin.** A read-only `AuditEvent` list with filters on actor role, outcome and action, search on actor id and patient id.

### 4. Edge cases

- Outside an HTTP request, nothing is written.
- Denials always write, even for a patient reaching for another patient's data, with the target's patient id.
- Volume: one row per patient in scope on each doctor or caregiver list call. Acceptable at demo scale; coalescing is a follow-up.
- Denial spam: an attacker can create denial rows. Accepted for a demo and recorded here.
- A few views check patient access inline instead of through the two chokepoints: in `carecircle/views.py`, the patient-self checks around the booking (L109) and the patient-context check (L332), and the patient branch of the cancel path (L694). Those are denials only (the request is refused, nothing leaks) and are not recorded.
- `DashboardMyPatientsView` lists linked patients' names only and is not audited.
- The doctor scope reads in the clinical views and `DashboardOverviewView` are covered as described in section 2.
- A deleted user leaves their events behind with the id and role snapshot; the API shows a placeholder name for a missing actor.

## Error handling and testing

- **Django tests:**
  - A doctor's access writes a row; a patient's own access writes none; a caregiver with an unaccepted link is denied and writes a denial.
  - A list scope writes one row per patient.
  - A failing write leaves access allowed and logs an error.
  - No request context writes nothing.
  - The admin has no add, change or delete permission.
  - The API returns only the caller's events, 403s other roles, and paginates.
  - The schema conformance test passes.
- **FastAPI tests:** `assert_patient_access` inserts through a fake pool for the same cases; a failing insert does not raise; the SQL contract test covers the `INSERT`.
- **Parity:** the existing access-parity test matrix is extended so both backends record the same outcome and action for each (role, relationship, method).
- **Frontend:** Vitest for the hook's option factories (keys include the patient id). The card is covered by `tsc`, the build and the manual checklist below.
- **Manual checklist (owner, before merge):**
  1. As a doctor, open a linked patient's documents; as that patient, the card shows the access with the doctor's name.
  2. As the patient, open your own documents repeatedly; no new rows appear.
  3. As a caregiver without an accepted link, request a patient's data; a denial appears for the patient.
  4. In the Django admin, the events are listed and cannot be added, edited or deleted.
  5. Stop the database briefly or force the audit write to fail; the patient data request still succeeds.

## Risks

- **A missed call site.** A new endpoint that checks access without going through the two chokepoints is not logged. The parity test (`backend/contract_tests/test_audit_parity.py`) checks that the two backends agree; it cannot detect an endpoint that skips both chokepoints.
- **Log gaps on failure** (fail open). Mitigation: error logging, and an alert once phase 2 exists.
- **Cross-backend drift.** The action mapping and event rules exist in two places. Mitigation: the parity test.
- **Row growth.** Unbounded by design for the demo; the dedupe window and a retention job are recorded follow-ups.
- **Polling volume.** A third party (a caregiver on Care Circle) viewing a document stuck in `pending` polls every 2 s for up to 10 minutes, and each tick writes a row: about 300 rows per page open per polled query (about 5 to 60 for normal processing). A patient polling their own documents writes nothing. A 60-second dedupe window is the recorded follow-up and is recommended before real use.

## Open items for the plan

- The exact route-name-to-label table for `resource_label`, and which routes map to `download`.
- Whether the Django middleware or a DRF mixin is the better home for the request context (middleware is the default).
- Where in `ManageCareTeam`'s neighbourhood the card sits in the layout.
