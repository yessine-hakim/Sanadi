# Care circle emails design

Date: 2026-11-11. Status: ready for owner review. The rest of gap fix B (notifications). Builds on email notifications ([spec](2026-11-05-email-notifications-design.md)) and care circle gaps ([spec](2026-10-29-care-circle-gaps-design.md)).

## Goal

People hear about care circle activity without opening the app. Today a booked or cancelled visit and a caregiver's family update are visible only in the app; nobody is told.

**Success criteria**
- When a visit is booked or cancelled, everyone involved except the person who acted gets one email within 5 minutes.
- When a caregiver posts a family update, the patient and the other caregivers get one email.
- No email carries a date, a name or any health detail. Each is a title plus a sign-in link.
- A retried request never sends the same email twice.

## What was decided and why

- **Three events (owner's choice):** visit booked, visit cancelled, family update posted. Rejected: visit reminders (owner did not pick them); visit outcomes (completed, no-show).
- **Title only (owner's choice).** Same rule as coordination emails. Rejected: date and time in the email (says when someone sees a doctor, and needs a per-user time zone that is not stored).
- **Family updates go to the patient and the other caregivers (owner's choice).** Rejected: patient only; no email. Agent-written updates are left out; coordination already emails them.
- **One recipient rule:** everyone involved except the person who acted. "Involved" is the patient, their accepted caregivers and, for a visit, its doctor.
- **The existing outbox, keyed by event (owner's choice).** Rows are written in the same transaction as the change, so a broker outage cannot lose an email, and the sender's retries, opt-out, unsubscribe and language rules apply unchanged. Rejected: one Celery task per email (duplicates the retry and opt-out logic; a broker outage at enqueue loses the email); a foreign key per source on the outbox (a migration per new event kind).
- **All three are optional for everyone,** doctors included: they follow `email_notifications`. Only crisis and review emails stay required for doctors.

## Scope

In scope: one outbox column and constraint, a link-path column, `queue_event` in `notifications/outbox.py`, `carecircle/notify.py`, calls from four views, three titles in en/fr/ar, tests, docs.

Out of scope: visit reminders (the unused `Appointment.reminder_sent` stays unused); visit outcome emails; consent-change emails; per-kind email preferences; dates or names in emails; HTML email; SMS and push; frontend changes.

## Design

### Outbox (`notifications`)

- `EmailNotification` gains:
  - `event_key = CharField(max_length=64, blank=True)`;
  - `link_path = CharField(max_length=64, blank=True)`: the dashboard path to link to; blank means the audience default in `content.PATHS`.
- `UniqueConstraint(fields=["event_key", "recipient", "title_key"], condition=~Q(event_key=""), name="uniq_email_per_event_recipient_title")`. The existing per-run constraint is unchanged.
- One migration. Existing rows get blank values.
- `outbox.queue_event(*, event_key: str, title_key: str, recipients: list[tuple[str, User]], link_paths: dict[str, str] | None = None) -> int`:
  - `recipients` is a list of `(audience, user)` pairs;
  - one row per recipient with a non-empty `email` and `email_notifications` on (`required=False`);
  - `language` from `preferred_language`, `link_path` from `link_paths.get(audience, "")`;
  - `bulk_create(ignore_conflicts=True)`; returns the number of rows created.
- `content.build_message` uses `row.link_path or PATHS[row.audience]`.
- `content.TITLES` gains, in en/fr/ar (fr and ar are a draft for native review):
  - `visit_booked`: "A visit was booked";
  - `visit_cancelled`: "A visit was cancelled";
  - `family_update`: "New family update".
- The body, the unsubscribe line, the headers and the unsubscribe page are unchanged.

### Recipient rule (`carecircle/notify.py`)

- `visit_booked(appt, actor)`, `visit_cancelled(appt, actor)`, `update_posted(update)`.
- People involved:
  - `("patient", appt.patient)`;
  - `("doctor", appt.doctor)` when set (visits only);
  - `("caregiver", c)` for every `PatientCaregiverLink` of the patient with status `accepted`.
- The actor is removed (for an update, its `caregiver`). A user listed twice is kept once.
- Event keys: `appt:<id>:booked`, `appt:<id>:cancelled`, `update:<id>`.
- Links: patient and caregiver go to `dashboard/care-circle`; a doctor's visit email goes to `dashboard/appointments`.
- `update_posted` does nothing for an update whose `source` is `agent`.

### Triggers

| View | Event |
|---|---|
| `DirectBookAppointmentView` (`carecircle/views/availability.py`) | after the appointment is created: `visit_booked(appt, request.user)` |
| `CancelAppointmentView` (`carecircle/views/appointments.py`) | after the status is saved: `visit_cancelled(appt, request.user)` |
| `DoctorAppointmentDetailView.patch` (`carecircle/views/doctor.py`) | only when the outcome is `cancelled`: `visit_cancelled(appt, request.user)` |
| `CareCircleUpdatesView.post` (`carecircle/views/updates.py`) | after the update is created: `update_posted(update)` |
| `MyDoctorDetailView.delete` (`carecircle/views/team.py`) | a patient removing a doctor cancels that doctor's future visits: `visit_cancelled(appt, request.user)` for each (added after the final review) |

- Each call runs inside the view's transaction (one is added where the view has none), so a rolled-back change writes no rows.
- Each view then calls `core.ai_tasks.enqueue_after_commit` for `notifications.send_pending`, so the email goes out within seconds. If the broker is down, the error is logged, the request still succeeds, and the 5-minute `email-sweep` sends it.

### Error handling

- **SMTP down:** the sender's existing retries (5 attempts, growing delay); rows that run out of attempts are marked `failed`.
- **Recipient without an address or opted out:** no row is written. If they change it before sending, the sender re-checks as it does today.
- **The same request twice, or a save repeated after a crash:** the event constraint drops the duplicate row.

## Testing

- **Django:**
  - `queue_event`: skips blank emails and opted-out users; a second call with the same key creates nothing; `link_path` is set per audience.
  - `notify`: for each of the three events, the right recipients and none for the actor; only accepted caregivers; agent updates send nothing; a visit with no doctor (`appt.doctor` null) still notifies the others.
  - Each of the four views: the expected rows after a success; no rows after a refused request (403, 404, 409); a doctor recording `completed` or `no_show` writes no rows; `send_pending` is enqueued on commit.
  - `build_message`: a doctor's visit email links to `dashboard/appointments`; the three titles exist in en, fr and ar.
- **Contract:** the existing checks; no new API operations, so no schema change.

## Review focus

- The person who acted must never get the email about their own action.
- A caregiver whose link is pending or rejected must get nothing.
- A refused booking or cancellation (wrong patient, already cancelled, started visit) must write no outbox row.
- No email text may name the patient, the doctor or the time.
- A doctor who has turned email off gets no visit emails, while crisis and review emails still reach them.

## Rollout

- Run `migrate`.
- SMTP must already be configured (see the email notifications spec).
- The fr and ar titles need native review.
