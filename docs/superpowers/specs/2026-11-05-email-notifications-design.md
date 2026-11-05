# Email notifications design

Date: 2026-11-05. Status: ready for owner review. Gap fix B (notifications outside the app), first step: email.

## Goal

People learn about important care messages without having Sanadi open. The main case: a doctor who is not logged in when a patient's crisis case opens. Every message the care-coordination rules already send in the app also produces a short email that says what kind of message it is and asks the person to sign in. SMS and push may follow later.

**Success criteria**
- An urgent coordination message (crisis, review request, very low glucose, critical risk) reaches each recipient's inbox within minutes, in their language.
- A daily digest produces at most one email per person, and none when nothing new was sent to them.
- No email contains a name, number, diagnosis or message text.
- An email is never lost when Redis restarts and is not sent twice when a task is redelivered (one resend is possible only if a worker dies between the provider accepting it and the row being marked sent).
- Anyone can turn email off from settings or from the link in any email; a doctor's crisis and review-request emails are always sent.

## What was decided and why

- **Coordination messages only (owner's choice).** One hook at the single place that writes them (`coordination/service.py`, the commit step). Rejected: urgent only (no daily email); adding appointment emails now (a second hook and template set; later step).
- **The alert title without details (owner's choice).** The subject and body carry the fixed title of the message kind, translated (for example "Urgent: very low glucose reading"). The titles are the fixed ones in `coordination/policy.py` (`URGENT_TITLES`, `DIGEST_TITLE`), never AI-written. Rejected: a notification with no title (owner wanted the title); the full message text (health data in inboxes). The owner accepts that the subject reveals the kind of alert.
- **A stored language per user (owner's choice).** Rejected: all three languages in every email.
- **One switch per user plus an unsubscribe link (owner's choice).** On by default. Exception: a doctor's emails for `crisis` and `review_requested` (the kinds that open a case and lock the patient's therapy) are always created. Rejected: no exception; separate switches for urgent and digest.
- **An outbox table, not a fire-and-forget task.** Redis is not persistent and job state lives in database rows (AGENTS.md). Rows are written in the same transaction as the in-app messages, so an email exists exactly when its message does.
- **Django's built-in email backend.** SMTP from environment settings; the console backend when no host is set. No new dependency; the owner picks the provider (Brevo, Azure Communication Services and Gmail SMTP for testing all speak SMTP).
- **No consent change.** Email carries no AI processing and no health details.

## Scope

In scope: the `notifications` Django app (outbox model, sending task, unsubscribe endpoints, preferences endpoint), two `User` fields, the hook in coordination, Celery beat entry, settings, a settings card and language sync in the frontend, API schema entries, docs.

Out of scope: email verification and password reset (D, account basics); appointment, human-written family update and consent-change emails; SMS and push; HTML email; per-kind preferences; bounce handling.

## Design

### Data (Django)

- `users.User` gains `preferred_language = CharField(max_length=2, choices=en/fr/ar, default="en")` and `email_notifications = BooleanField(default=True)`. One migration in `users`.
- New app `notifications` with `EmailNotification`:
  - `recipient` (FK User, cascade), `audience` (`patient` | `doctor` | `caregiver`), `title_key` (a key of `URGENT_TITLES` or `digest`), `language` (snapshot of `preferred_language` at creation), `run` (FK `coordination.CoordinationRun`, null on delete), `status` (`pending` | `sent` | `failed`, default `pending`), `attempts` (int, default 0), `last_error` (short exception type name, blank), `created_at`, `sent_at` (null).
  - Index on `(status, created_at)`.
  - Read-only Django admin list (filter by status, audience).

### Creating rows (coordination hook)

Inside the existing `transaction.atomic()` block of the coordination commit step, after the in-app messages of each batch are written, call `notifications.outbox.queue(...)` once per batch:

- **Recipients:** the patient when a patient `HealthAlert` is written; every doctor with a `PatientDoctorLink` to the patient when a doctor `HealthAlert` is written (the same doctors who see doctor alerts); each caregiver who receives a `FamilyUpdate` in that batch.
- **Skipped:** a recipient with an empty email address, or with `email_notifications` off. Exception: `audience == "doctor"` and the batch contains a `crisis` or `review_requested` signal — created regardless of the switch (never regardless of a missing address).
- **title_key:** an urgent batch uses the same key `urgent_title` picks; a digest batch uses `digest`.
- **One per person per run:** a recipient gets at most one row per `(run, title_key)`; a digest run that writes both an urgent and a notable batch gives a person at most one urgent and one digest email.
- After the transaction commits, enqueue `notifications.send_pending` (on-commit; a broker error is logged and left to the sweep).

### Sending

- Celery task `notifications.send_pending` (name registered like the coordination tasks; `acks_late`, idempotent): selects up to 50 `pending` rows with `attempts < 5`, oldest first, `select_for_update(skip_locked=True)`; for each, builds the message and sends it with `django.core.mail.EmailMessage`; on success sets `sent`/`sent_at`; on failure increments `attempts`, stores the exception type name, and sets `failed` at 5 attempts. A recipient whose address became empty is marked `failed` with `no_address`.
- Celery beat runs `notifications.send_pending` every 5 minutes (the sweep).
- Logs carry row ids, status and exception type only, never addresses, names or titles.

### Content (`notifications/content.py`)

Fixed plain text per language (en, fr, ar), never generated:

- **Subject:** `Sanadi: <title>`, where `<title>` is the translated title of `title_key` (the English values are today's `URGENT_TITLES` / `DIGEST_TITLE`).
- **Body:** the title; one line "You have a new message in Sanadi. Sign in to read it." (translated); the link; a blank line; "Turn off these emails: <unsubscribe link>" (translated).
- **Link:** `<FRONTEND_PUBLIC_URL>/<language>/<path>`, path by audience: patient `dashboard`, doctor `dashboard/clinical`, caregiver `dashboard/care-circle`.
- **Headers:** `List-Unsubscribe: <unsubscribe URL>` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`.
- The fr and ar strings are a draft for the owner's native-speaker review.

### Unsubscribe and preferences

- Token: `django.core.signing.TimestampSigner(salt="notifications.unsubscribe")` over the user id, `max_age` 365 days.
- `GET /api/v1/notifications/unsubscribe?token=…` (no login): returns a small HTML page in the recipient's language with one "Turn off email" button that POSTs the same token. It changes nothing (inbox link scanners prefetch links).
- `POST /api/v1/notifications/unsubscribe` (no login, token in query or form body; also the RFC 8058 one-click target): sets `email_notifications = False`, returns a short confirmation page. A bad or expired token returns 400 with a plain message and changes nothing. CSRF-exempt (no session is involved; the token is the authorisation).
- `GET/PATCH /api/v1/me/notifications` (logged in): `{email_notifications: bool, preferred_language: "en"|"fr"|"ar", has_email: bool}`; PATCH accepts the first two. Both operations go in `core/api_schema.py` `ALLOWED_OPERATIONS` with declared serializers; `make api-schema` regenerates the frontend types.
- Both paths sit under the existing `/api/v1` prefix in `frontend/lib/backend-routes.json`, so the frontend proxy already forwards them; no routing change.

### Settings (`core/settings.py`, `backend/.env.example`)

`EMAIL_HOST`, `EMAIL_PORT` (587), `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` (secret, only in `backend/.env`), `EMAIL_USE_TLS` (true), `DEFAULT_FROM_EMAIL`, `FRONTEND_PUBLIC_URL`. No `EMAIL_HOST` means `django.core.mail.backends.console.EmailBackend`. `.env.example` gets commented examples, no values.

### Frontend

- `frontend/lib/queries/`: a query hook for `GET /api/v1/me/notifications` and a mutation for PATCH (typed client from the generated schema; query key includes the user id).
- Settings page: a "Notifications" card next to the privacy card: the email switch (disabled with a short note when `has_email` is false). Copy in en, fr, ar.
- Language sync: the dashboard layout PATCHes `preferred_language` when the current locale differs from the stored one (this covers the language switcher and users who never switch).

### Data flow

coordination commit (in-app messages + outbox rows, one transaction) → on commit: `send_pending` → SMTP → `sent`; failure → retried by the 5-minute sweep, `failed` after 5 attempts.

## Testing

Django (`manage.py test`, pgvector Postgres; `locmem` email backend):

- Outbox: an urgent crisis run creates rows for the patient, every linked doctor and each caregiver; a recipient without email or with the switch off gets none; a doctor with the switch off still gets a crisis row and a review-request row but not a glucose-low row; a digest run gives one digest row per person and none for a person who got no message; title keys match `urgent_title`.
- Atomicity: a run that raises `Superseded` leaves no rows.
- Sending: pending rows are sent once and marked `sent`; a second task run sends nothing; a backend error increments `attempts`, and the fifth failure sets `failed`; an emptied address is `failed` with `no_address`; logs hold no address or title.
- Content: subject and body for each language and audience; the link path and language; both unsubscribe headers; no patient name, number or message text in any email built from a fixture run.
- Unsubscribe: GET changes nothing; POST with a valid token turns the switch off; a forged token and an expired token return 400 and change nothing.
- Preferences: GET returns the three fields; PATCH updates the two; invalid language is 400; anonymous is 401.
- Migrations check and the API schema check stay green.

Frontend (Vitest): the card renders the switch state and disables it without an email; toggling calls PATCH; the language sync PATCHes only when the locale differs.

Live check (owner, dev stack): with `EMAIL_HOST` unset, a seeded crisis run prints the emails in the worker log; with a real SMTP account, one email arrives in each language and the unsubscribe button works.

## Review focus

- An outbox insert that fails rolls back the whole coordination run on purpose (an email exists exactly when its message does); the existing task retry and urgent sweep repeat the run, so no in-app message is lost.
- A patient with many linked doctors or caregivers must not slow the coordination transaction noticeably (rows only, no sending inside it).
- An address with a typo receives titles; email verification comes with D.
- A row whose recipient was deleted cascades away.

## Rollout

The owner chooses an SMTP provider, sets the email variables in `backend/.env` and `FRONTEND_PUBLIC_URL`, and checks the provider's sending domain setup (SPF, DKIM). A native speaker reviews the fr and ar strings.
