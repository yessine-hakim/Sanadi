# Care Circle Emails Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Email everyone involved, except the actor, when a visit is booked or cancelled or a caregiver posts a family update; title only, through the existing outbox.

**Architecture:** `EmailNotification` gains an `event_key` (with a partial unique constraint) and a `link_path`. `notifications/outbox.py` gains `queue_event`. `carecircle/notify.py` holds the recipient rule and is called inside four views' transactions, which then enqueue `notifications.send_pending` on commit.

**Tech Stack:** Django, DRF, Celery (existing `notifications.send_pending` sender).

**Spec:** `docs/superpowers/specs/2026-11-11-care-circle-emails-design.md`

## Global Constraints

- Titles only: no date, time, name or health detail in any email. The body, unsubscribe line and headers stay those of `notifications/content.py`.
- New title keys and text (fr and ar are a draft for native review):
  - `visit_booked`: en "A visit was booked", fr "Une consultation a été réservée", ar "تم حجز موعد"
  - `visit_cancelled`: en "A visit was cancelled", fr "Une consultation a été annulée", ar "تم إلغاء موعد"
  - `family_update`: en "New family update", fr "Nouvelle mise à jour de la famille", ar "تحديث جديد من العائلة"
- Event keys: `appt:<id>:booked`, `appt:<id>:cancelled`, `update:<id>`.
- Links: patient and caregiver → `dashboard/care-circle`; a doctor's visit email → `dashboard/appointments`.
- Recipients: patient, accepted caregivers (`PatientCaregiverLink.status == "accepted"`), and for visits the visit's doctor; minus the actor; each user once.
- All rows `required=False`; written only for users with a non-empty `email` and `email_notifications` on.
- Rows are written inside the view's transaction; `send_pending` is enqueued only through `core.ai_tasks.enqueue_after_commit`.
- Agent-written family updates (`source == "agent"`) send nothing here.
- Tests run against `sanadi_contract`: `cd backend/django_app && DATABASE_URL=postgresql://sanadi:sanadi@localhost:5432/sanadi_contract ../.venv/Scripts/python.exe manage.py test <labels> --noinput`. Never the dev database.
- Commits carry no AI attribution.

## Review Focus

- A refused request (403, 404, 409, 400) must write no outbox row — pinned in Task 3 per view.
- The actor never receives an email about their own action, including a caregiver who booked — Task 2.
- A caregiver whose link is pending or rejected gets nothing — Task 2.
- A doctor recording `completed` or `no_show` writes no rows — Task 3.
- The same event queued twice yields one row per recipient — Task 1.

---

### Task 1: Outbox event rows and content

**Files:**
- Modify: `backend/django_app/notifications/models.py`, `notifications/outbox.py`, `notifications/content.py`
- Create: `backend/django_app/notifications/migrations/0003_email_event_key_link_path.py` (via `makemigrations notifications`)
- Test: `backend/django_app/notifications/tests/test_queue_event.py`, add to `notifications/tests/test_content.py`

**Interfaces:**
- Produces: `queue_event(*, event_key: str, title_key: str, recipients: list[tuple[str, User]], link_paths: dict[str, str] | None = None) -> int` in `notifications/outbox.py`; fields `EmailNotification.event_key`, `EmailNotification.link_path`; title keys `visit_booked`, `visit_cancelled`, `family_update`.

- [ ] **Step 1: Write the failing tests** (`test_queue_event.py`, users from `coordination.tests.factories`)

```python
def test_writes_one_row_per_recipient(self):
    n = queue_event(event_key="appt:1:booked", title_key="visit_booked",
                    recipients=[("patient", self.p), ("doctor", self.d)],
                    link_paths={"doctor": "dashboard/appointments"})
    self.assertEqual(n, 2)
    row = EmailNotification.objects.get(recipient=self.d)
    self.assertEqual((row.event_key, row.link_path, row.required, row.run_id), ("appt:1:booked", "dashboard/appointments", False, None))
    self.assertEqual(EmailNotification.objects.get(recipient=self.p).link_path, "")

def test_skips_blank_email_and_opted_out(self):  # make_patient(email=""), make_caregiver(email_notifications=False) → 0 rows

def test_same_event_twice_creates_nothing_new(self):  # second identical call returns 0; count stays 2

def test_language_is_recipient_preferred_language(self):  # preferred_language="fr" → row.language == "fr"
```

In `test_content.py`:

```python
def test_link_path_overrides_audience_default(self):  # row with audience "doctor", link_path "dashboard/appointments" → body contains f"/en/dashboard/appointments" and not "dashboard/clinical"

def test_care_circle_titles_in_every_language(self):
    for key in ("visit_booked", "visit_cancelled", "family_update"):
        self.assertEqual(set(TITLES[key]), {"en", "fr", "ar"})
    self.assertEqual(TITLES["visit_booked"]["en"], "A visit was booked")
```

- [ ] **Step 2: Run to verify they fail**

Run: `... manage.py test notifications --noinput`
Expected: FAIL (ImportError on `queue_event` / missing fields).

- [ ] **Step 3: Implement**
  - Model: `event_key = CharField(max_length=64, blank=True)`, `link_path = CharField(max_length=64, blank=True)`; constraint `UniqueConstraint(fields=["event_key", "recipient", "title_key"], condition=~Q(event_key=""), name="uniq_email_per_event_recipient_title")`. Run `makemigrations notifications`.
  - `queue_event` as in Interfaces; `bulk_create(ignore_conflicts=True)`, return `len(...)` of the created list as `queue` does. Leave `queue` unchanged.
  - `build_message`: link uses `row.link_path or PATHS[row.audience]`. Add the three `TITLES` entries from Global Constraints.

- [ ] **Step 4: Run to verify they pass**

Run: `... manage.py test notifications coordination --noinput` and `... manage.py makemigrations --check --dry-run`
Expected: OK; "No changes detected".

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/notifications
git commit -m "feat(notifications): event-keyed outbox rows with a link path"
```

### Task 2: Recipient rule

**Files:**
- Create: `backend/django_app/carecircle/notify.py`
- Test: `backend/django_app/carecircle/tests/test_notify.py`

**Interfaces:**
- Consumes: `queue_event` (Task 1).
- Produces: `visit_booked(appt: Appointment, actor: User) -> int`, `visit_cancelled(appt: Appointment, actor: User) -> int`, `update_posted(update: FamilyUpdate) -> int` (rows created).

- [ ] **Step 1: Write the failing tests** (patient `p`, doctor `d` linked, accepted caregivers `c1`, `c2`, pending caregiver `c3`; all with emails via factories)

```python
def test_booked_by_patient(self):  # visit_booked(appt, p) → recipients {d, c1, c2}; d's row link_path "dashboard/appointments"; c1's "dashboard/care-circle"; event_key f"appt:{appt.pk}:booked"; title "visit_booked"

def test_booked_by_caregiver_skips_that_caregiver(self):  # visit_booked(appt, c1) → {p, d, c2}

def test_cancelled_by_doctor(self):  # visit_cancelled(appt, d) → {p, c1, c2}; event_key f"appt:{appt.pk}:cancelled"

def test_pending_and_rejected_caregivers_get_nothing(self):  # c3 pending, c4 rejected → never recipients

def test_visit_without_doctor_still_notifies_others(self):  # appt.doctor=None, visit_booked(appt, p) → {c1, c2}

def test_update_posted(self):  # human update by c1 → {p, c2}; event_key f"update:{u.pk}"; title "family_update"; doctor gets nothing

def test_agent_update_sends_nothing(self):  # source="agent" → returns 0, no rows

def test_user_listed_twice_gets_one_row(self):  # caregiver also set as appt.caregiver → one row for them
```

- [ ] **Step 2: Run to verify they fail**

Run: `... manage.py test carecircle.tests.test_notify --noinput`
Expected: FAIL (ModuleNotFoundError `carecircle.notify`).

- [ ] **Step 3: Implement `carecircle/notify.py`**

One private helper builds the `(audience, user)` list (patient, doctor if set, accepted caregivers via `PatientCaregiverLink.objects.filter(patient=..., status="accepted").select_related("caregiver")`), drops the actor by pk and de-duplicates by pk; the three public functions call `queue_event` with the keys, title keys and `link_paths={"doctor": "dashboard/appointments", "patient": "dashboard/care-circle", "caregiver": "dashboard/care-circle"}`.

- [ ] **Step 4: Run to verify they pass**

Run: `... manage.py test carecircle.tests.test_notify --noinput`
Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/carecircle/notify.py backend/django_app/carecircle/tests/test_notify.py
git commit -m "feat(carecircle): recipient rule for visit and update emails"
```

### Task 3: Wire the views, docs

**Files:**
- Modify: `carecircle/views/availability.py` (`DirectBookAppointmentView`), `carecircle/views/appointments.py` (`CancelAppointmentView`), `carecircle/views/doctor.py` (`DoctorAppointmentDetailView.patch`), `carecircle/views/updates.py` (`CareCircleUpdatesView.post`), `AGENTS.md`, `backend/README.md`
- Test: `backend/django_app/carecircle/tests/test_emails.py` (extends `carecircle.tests.helpers.CareCircleTestCase`; set `email` on the setUp users, which have none)

**Interfaces:**
- Consumes: `visit_booked`, `visit_cancelled`, `update_posted` (Task 2); `enqueue_after_commit` (`core.ai_tasks`); `notifications.tasks.send_pending` (import lazily inside the view function, as `coordination/service.py` does).

- [ ] **Step 1: Write the failing tests** (patch `carecircle.views.<module>.enqueue_after_commit` where each view looks it up; reuse the request shapes from `test_direct_booking.py`, `test_appointments.py`, `test_doctor_appointments.py`)

```python
def test_patient_booking_emails_doctor_and_caregiver(self):  # 201 → rows for doctor and caregiver, none for patient; enqueue called with send_pending

def test_refused_booking_writes_no_rows(self):  # 409 overlap and 403 unlinked doctor → EmailNotification count 0

def test_patient_cancel_emails_doctor_and_caregiver(self):  # 200 → rows {doctor, caregiver}, event "appt:<id>:cancelled"

def test_cancel_of_cancelled_or_others_appointment_writes_no_rows(self):  # 400 already cancelled; 404 other patient's → 0 rows

def test_doctor_cancel_emails_patient_and_caregiver(self):  # 200 → rows {patient, caregiver}

def test_doctor_completed_or_no_show_writes_no_rows(self):  # started visit, status "completed" → 200, 0 rows; same for "no_show"

def test_caregiver_update_emails_patient(self):  # 201 → row for patient only (single caregiver), title "family_update"

def test_refused_update_writes_no_rows(self):  # outsider caregiver → 403, 0 rows

def test_opted_out_doctor_gets_no_visit_email(self):  # doctor.email_notifications=False → booking 201, no doctor row
```

- [ ] **Step 2: Run to verify they fail**

Run: `... manage.py test carecircle.tests.test_emails --noinput`
Expected: FAIL (no rows written).

- [ ] **Step 3: Implement**
  - Booking: call `visit_booked(appt, request.user)` right after `Appointment.objects.create` inside the existing `atomic()`, then `enqueue_after_commit(send_pending)` inside it too.
  - Cancel (patient/caregiver): after `appt.save(...)` inside the existing `atomic()`.
  - Doctor patch: only when `outcome == "cancelled"`, after `appt.save(...)` inside the existing `atomic()`.
  - Updates post: wrap the `create` in `transaction.atomic()` and call `update_posted(update)` plus the enqueue inside it.

- [ ] **Step 4: Run to verify they pass, then the suite**

Run: `... manage.py test carecircle notifications --noinput`, then `... manage.py test --parallel 4 --noinput`, then `cd backend && .venv/Scripts/python.exe -m ruff check .`
Expected: OK; all tests OK; ruff clean.

- [ ] **Step 5: Docs**
  - `AGENTS.md` roadmap: one bullet after the account basics one: "Care circle emails (rest of gap fix B: visit booked, visit cancelled, family update; title only, event-keyed outbox rows): implemented on branch `feat/care-circle-emails`; [spec](docs/superpowers/specs/2026-11-11-care-circle-emails-design.md), [plan](docs/superpowers/plans/2026-11-11-care-circle-emails.md)."
  - `backend/README.md`: in the email notifications paragraph, one sentence that visit booked/cancelled and caregiver family updates also queue emails, following each user's email switch.

- [ ] **Step 6: Commit**

```bash
git add backend/django_app/carecircle AGENTS.md backend/README.md
git commit -m "feat(carecircle): email on visit booked, cancelled and family update"
```
