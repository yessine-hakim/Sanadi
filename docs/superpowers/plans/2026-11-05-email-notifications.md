# Email Notifications Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every care-coordination message also produces a short, detail-free email (translated title plus a sign-in link) to each recipient, through a database outbox and a Celery sender.

**Architecture:** A new Django app `notifications` owns the `EmailNotification` outbox, the fixed email content, the `send_pending` task and the unsubscribe and preference endpoints. Coordination's commit transaction writes the outbox rows next to the in-app messages and queues the sender on commit; beat re-runs it every 5 minutes. The frontend adds a settings card and syncs the user's language.

**Tech Stack:** Django, Django REST Framework, Celery (Redis broker), Django's email backend (SMTP or console), Next.js 16 with next-intl and TanStack Query, Vitest.

**Spec:** [docs/superpowers/specs/2026-11-05-email-notifications-design.md](../specs/2026-11-05-email-notifications-design.md)

## Global Constraints

- No email contains a name, number, diagnosis or message text: only the translated fixed title, one fixed line, the sign-in link and the unsubscribe link.
- English titles are exactly today's `coordination/policy.py` `URGENT_TITLES` values and `DIGEST_TITLE`; title keys are `crisis`, `review_requested`, `risk_critical`, `glucose_low`, `digest`.
- Languages `en`, `fr`, `ar`; `preferred_language` default `"en"`; `email_notifications` default `True`.
- A doctor's row for a batch containing a `crisis` or `review_requested` signal is created and sent regardless of `email_notifications`; never without an address.
- Outbox rows are written inside coordination's existing `transaction.atomic()` block; the sender is queued with `core.ai_tasks.enqueue_after_commit`.
- Sender: at most 50 rows per run, `attempts < 5`, `failed` at 5 attempts; beat every 5 minutes (`crontab(minute="*/5")`).
- Unsubscribe token: `TimestampSigner(salt="notifications.unsubscribe")`, `max_age` 365 days; GET never changes anything; POST does.
- Links: `<FRONTEND_PUBLIC_URL>/<language>/<path>`, path patient `dashboard`, doctor `dashboard/clinical`, caregiver `dashboard/care-circle`; unsubscribe `<FRONTEND_PUBLIC_URL>/api/v1/notifications/unsubscribe?token=…`.
- Headers `List-Unsubscribe` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`.
- Logs carry row ids, status and exception type names only; never addresses, names or titles.
- No new dependency; no FastAPI change; no consent change; no change to in-app messages.
- Django tests need Docker and pgvector Postgres: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test <apps>`. Never test or migrate against the dev database by hand. Do not paste raw test failure output into reports.
- Never read `backend/.env`, `backend/litellm.env`, `backend/jwt-private.env*` or `backend/litellm_config.yaml`.
- Commits carry no AI attribution (no `Co-Authored-By`, no "Generated with").

## Review Focus

1. The on-commit sender and the 5-minute sweep run at the same moment: each row is sent once. (Task 4 `test_row_claimed_by_another_run_is_skipped`.)
2. An SMTP server that hangs must not hold a worker for the 900 s task limit: `EMAIL_TIMEOUT = 10`. (Task 1 `test_email_timeout_is_set`.)
3. A user who turns email off after a row was created gets no pending email, except a doctor's crisis or review row. (Task 4 `test_opted_out_after_queueing_is_not_sent`.)
4. Arabic subjects and bodies encode correctly and the Arabic unsubscribe page is right-to-left. (Task 2 `test_arabic_message_encodes`; Task 5 `test_arabic_page_is_rtl`.)
5. A new urgent kind added to `URGENT_TITLES` later without translations fails a test instead of sending an English or broken subject. (Task 2 `test_every_title_key_has_three_languages`.)

---

### Task 1: User fields, outbox model and email settings

**Files:**
- Modify: `backend/django_app/users/models.py` (`User`), new migration in `users/migrations/`
- Create: `backend/django_app/notifications/__init__.py`, `apps.py`, `models.py`, `admin.py`, `migrations/0001_initial.py`, `tests/__init__.py`, `tests/test_models.py`
- Modify: `backend/django_app/core/settings.py` (`INSTALLED_APPS`, email settings), `backend/.env.example`

**Interfaces:**
- Produces: `User.preferred_language: str` (choices en/fr/ar, default "en"), `User.email_notifications: bool` (default True); `notifications.models.EmailNotification` with fields `recipient` (FK User, CASCADE, related_name `email_notifications_sent`), `audience` (CharField 16, choices patient/doctor/caregiver), `title_key` (CharField 32), `language` (CharField 2), `required` (bool, default False — the doctor case exception), `run` (FK `coordination.CoordinationRun`, SET_NULL, null), `status` (CharField 16, choices pending/sent/failed, default pending), `attempts` (int, default 0), `last_error` (CharField 64, blank), `created_at` (auto_now_add), `sent_at` (null); index on `(status, created_at)`; `UniqueConstraint(fields=["run", "recipient", "title_key"], name="uniq_email_per_run_recipient_title")`.

- [ ] **Step 1: Write the failing tests** (`notifications/tests/test_models.py`, `django.test.TestCase`)

```python
def test_user_defaults(self):
    u = User.objects.create_user("p1", password="x")
    self.assertEqual((u.preferred_language, u.email_notifications), ("en", True))

def test_email_notification_defaults(self):
    row = EmailNotification.objects.create(recipient=u, audience="patient", title_key="crisis", language="fr")
    self.assertEqual((row.status, row.attempts, row.required, row.sent_at), ("pending", 0, False, None))

def test_one_row_per_run_recipient_and_title(self):
    # second create with the same run, recipient, title_key raises IntegrityError

def test_email_timeout_is_set(self):
    self.assertEqual(settings.EMAIL_TIMEOUT, 10)
```

(No test asserts the console fallback: Django's test runner always swaps in the in-memory backend, so tests never send real mail even when `backend/.env` sets `EMAIL_HOST`.)

- [ ] **Step 2: Run them to verify they fail**

Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test notifications`
Expected: import error (no `notifications` app).

- [ ] **Step 3: Implement**

`User` fields as in Interfaces; `notifications` app (`NotificationsConfig`, `default_auto_field` like the other apps) added to `INSTALLED_APPS` after `consent`; model and migrations (`makemigrations users notifications`). Admin: read-only list of `recipient`, `audience`, `title_key`, `status`, `attempts`, `created_at`, `sent_at`, filters on `status` and `audience`, no add/change/delete permission (as `coordination` admin does).

Settings, read with `os.getenv` like the rest of `settings.py`: `EMAIL_HOST` (default ""), `EMAIL_PORT` (int, default 587), `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` (default true), `DEFAULT_FROM_EMAIL` (default `"Sanadi <no-reply@localhost>"`), `FRONTEND_PUBLIC_URL` (default `"http://localhost:3000"`, trailing slash stripped), `EMAIL_TIMEOUT = 10`, and `EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST else "django.core.mail.backends.console.EmailBackend"`. `.env.example`: a commented block naming each variable with no values and one line saying the password belongs only in `backend/.env`.

- [ ] **Step 4: Run tests and the migrations check**

Run: `../.venv/Scripts/python.exe manage.py test notifications users` then `../.venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: tests pass; "No changes detected".

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/users backend/django_app/notifications backend/django_app/core/settings.py backend/.env.example
git commit -m "feat(notifications): email outbox model, user language and email switch, email settings"
```

---

### Task 2: Email content and unsubscribe tokens

**Files:**
- Create: `backend/django_app/notifications/content.py`, `notifications/tokens.py`
- Test: `backend/django_app/notifications/tests/test_content.py`

**Interfaces:**
- Consumes: Task 1 `EmailNotification`, settings `FRONTEND_PUBLIC_URL`, `DEFAULT_FROM_EMAIL`.
- Produces: `TITLES: dict[str, dict[str, str]]` (title_key → language → title); `TEXT: dict[str, dict[str, str]]` (string id → language → text) for `body`, `unsubscribe_line`, `page_button`, `page_done`, `page_invalid`; `build_message(row: EmailNotification) -> EmailMessage`; `tokens.make_token(user_id: int) -> str`; `tokens.read_token(token: str) -> int | None` (None when forged or older than 365 days); `unsubscribe_url(user_id: int) -> str`.

- [ ] **Step 1: Write the failing tests**

```python
def test_every_title_key_has_three_languages(self):
    self.assertEqual(set(TITLES), set(URGENT_TITLES) | {"digest"})
    for key, by_lang in TITLES.items():
        self.assertEqual(set(by_lang), {"en", "fr", "ar"}, key)

def test_english_titles_match_coordination(self):
    for key, title in URGENT_TITLES.items():
        self.assertEqual(TITLES[key]["en"], title)
    self.assertEqual(TITLES["digest"]["en"], DIGEST_TITLE)

@parameterized over (language, audience, path) for en/fr/ar × patient dashboard / doctor dashboard/clinical / caregiver dashboard/care-circle:
def test_subject_body_and_link(self):
    msg = build_message(row)
    self.assertEqual(msg.subject, f"Sanadi: {TITLES['glucose_low'][language]}")
    self.assertIn(f"http://testserver-front/{language}/{path}", msg.body)   # FRONTEND_PUBLIC_URL overridden in the test
    self.assertIn(TEXT["body"][language], msg.body)
    self.assertEqual(msg.to, [row.recipient.email])

def test_unsubscribe_headers(self):
    msg = build_message(row)
    self.assertEqual(msg.extra_headers["List-Unsubscribe"], f"<{unsubscribe_url(row.recipient_id)}>")
    self.assertEqual(msg.extra_headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")

def test_no_personal_details(self):
    # recipient first_name "Amina", last_name "Ben Salah", username "amina"; built message body and subject contain none of them

def test_arabic_message_encodes(self):
    msg = build_message(row_with_language("ar"))
    raw = msg.message().as_bytes()   # must not raise
    self.assertIn(b"Subject:", raw)

def test_token_round_trip_forged_and_expired(self):
    t = make_token(7)
    self.assertEqual(read_token(t), 7)
    self.assertIsNone(read_token(t + "x"))
    # with TimestampSigner time patched 366 days ahead (freeze via unittest.mock on time.time), read_token(t) is None
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test notifications.tests.test_content`
Expected: import errors.

- [ ] **Step 3: Implement**

`build_message`: `EmailMessage(subject, body, from_email=settings.DEFAULT_FROM_EMAIL, to=[row.recipient.email], headers={...})`. Body lines, joined with `\n`: title; `TEXT["body"][lang]`; link; empty line; `f'{TEXT["unsubscribe_line"][lang]} {unsubscribe_url(...)}'`. `unsubscribe_url` = `f"{FRONTEND_PUBLIC_URL}/api/v1/notifications/unsubscribe?" + urlencode({"token": make_token(user_id)})`. Paths in a module dict `PATHS = {"patient": "dashboard", "doctor": "dashboard/clinical", "caregiver": "dashboard/care-circle"}`. One-line comment above `TITLES`/`TEXT`: fr and ar are a draft for native review.

Exact copy:

| id | en | fr | ar |
|---|---|---|---|
| crisis | Urgent: crisis support | Urgent : soutien en situation de crise | عاجل: دعم في حالة أزمة |
| review_requested | Urgent: clinician review requested | Urgent : examen par un clinicien demandé | عاجل: طلب مراجعة من الطبيب |
| risk_critical | Urgent: risk is now critical | Urgent : le risque est désormais critique | عاجل: أصبح الخطر حرجًا |
| glucose_low | Urgent: very low glucose reading | Urgent : glycémie très basse | عاجل: قراءة سكر منخفضة جدًا |
| digest | Daily care summary | Résumé quotidien des soins | ملخص الرعاية اليومي |
| body | You have a new message in Sanadi. Sign in to read it. | Vous avez un nouveau message dans Sanadi. Connectez-vous pour le lire. | لديك رسالة جديدة في Sanadi. سجّل الدخول لقراءتها. |
| unsubscribe_line | Turn off these emails: | Désactiver ces e-mails : | إيقاف هذه الرسائل: |
| page_button | Turn off email | Désactiver les e-mails | إيقاف البريد الإلكتروني |
| page_done | Email notifications are off. | Les notifications par e-mail sont désactivées. | تم إيقاف إشعارات البريد الإلكتروني. |
| page_invalid | This link is not valid. | Ce lien n'est pas valide. | هذا الرابط غير صالح. |

- [ ] **Step 4: Run the tests**

Run: `../.venv/Scripts/python.exe manage.py test notifications`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/notifications
git commit -m "feat(notifications): fixed email content in en, fr, ar and unsubscribe tokens"
```

---

### Task 3: Outbox rows from coordination

**Files:**
- Create: `backend/django_app/notifications/outbox.py`
- Modify: `backend/django_app/coordination/policy.py` (`urgent_title_key`), `backend/django_app/coordination/service.py` (commit step), `backend/django_app/coordination/README.md` (one paragraph: email)
- Test: `backend/django_app/notifications/tests/test_outbox.py`

**Interfaces:**
- Consumes: Task 1 model; `coordination.tests.factories` (`make_patient`, `make_doctor`, `make_caregiver`, `link_doctor`, `link_caregiver`); `coordination.tests.test_service.fake_compose` pattern (copy it, do not import across test modules).
- Produces: `policy.urgent_title_key(signals) -> str` (the key `urgent_title` uses; `urgent_title` becomes `URGENT_TITLES[urgent_title_key(signals)]`); `outbox.queue(run, patient, *, title_key: str, audiences: set[str], caregivers: list[User], case: bool) -> int` (rows created); `outbox.CASE_KINDS` is not duplicated — `case` is computed in the service from its existing `CASE_KINDS`.

- [ ] **Step 1: Write the failing tests** (build a team: patient with email, two linked doctors with email, one accepted caregiver with email; run `coordination.service.evaluate` with compose patched like `test_service.py`)

```python
def test_urgent_crisis_creates_rows_for_patient_doctors_and_caregiver(self):
    # crisis event → evaluate(reason="event") → rows: patient (audience patient), both doctors, caregiver; all title_key "crisis", status pending

def test_missing_email_or_switch_off_gets_no_row(self):
    # patient.email = "" ; caregiver.email_notifications = False → no rows for them

def test_doctor_switch_off_still_gets_case_rows_but_not_others(self):
    # doctor.email_notifications = False: crisis run → doctor row with required=True; glucose_low run → no doctor row

def test_doctor_without_email_never_gets_a_row(self):

def test_digest_gives_one_row_per_person_and_none_without_message(self):
    # notable signal (e.g. lab_out_of_range: patient + doctor only) with reason="digest" → one "digest" row each for patient and doctors, none for the caregiver

def test_language_snapshot(self):
    # patient.preferred_language = "ar" → row.language == "ar"

def test_superseded_run_leaves_no_rows(self):
    # mark the signals sent before the commit step (as test_service does for Superseded) → no EmailNotification rows

def test_sender_is_queued_on_commit(self):
    with self.captureOnCommitCallbacks(execute=False) as callbacks: evaluate(...)
    # one callback enqueues notifications.send_pending (patch the task's .delay and run the callbacks)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test notifications.tests.test_outbox`
Expected: failures (no rows / missing module).

- [ ] **Step 3: Implement**

`outbox.queue`: recipients are the patient if `"patient" in audiences`; every `PatientDoctorLink.doctor` for the patient if `"doctor" in audiences`; `caregivers` if `"caregiver" in audiences`. Skip users with an empty `email`; skip users with `email_notifications` False unless audience is `doctor` and `case` is True (those rows get `required=True`). Create with `bulk_create(..., ignore_conflicts=True)`; `language=user.preferred_language`; `run=run`. Return the count of rows created.

`service.py`, inside the existing atomic block, per batch after its in-app messages: `audiences = {a for a in ("patient", "doctor", "caregiver") if texts[a]}`; `title_key = urgent_title_key(signals) if urgency == "urgent" else "digest"`; `case = any(s.kind in CASE_KINDS for s in signals)`; `outbox.queue(run, patient, title_key=..., audiences=..., caregivers=caregivers, case=case)`. After the loop and still inside the block: `enqueue_after_commit(send_pending)` once if any row was created (import `send_pending` lazily inside the function to avoid an import cycle). `send_pending` is defined in Task 4; until then, the test patches `notifications.tasks.send_pending`, so create `notifications/tasks.py` with a stub `@shared_task(name="notifications.send_pending") def send_pending() -> int: return 0` in this task.

README: one paragraph in "Flow" saying each message batch also writes `EmailNotification` rows in the same transaction (title only, no details) and that `notifications.send_pending` sends them.

- [ ] **Step 4: Run notifications and coordination tests**

Run: `../.venv/Scripts/python.exe manage.py test notifications coordination`
Expected: all pass (existing coordination tests unchanged).

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/notifications backend/django_app/coordination
git commit -m "feat(notifications): coordination writes email outbox rows with its messages"
```

---

### Task 4: Sending task and sweep

**Files:**
- Modify: `backend/django_app/notifications/tasks.py` (replace the stub), `backend/django_app/core/settings.py` (`CELERY_BEAT_SCHEDULE`)
- Test: `backend/django_app/notifications/tests/test_tasks.py`

**Interfaces:**
- Consumes: Task 1 model, Task 2 `build_message`.
- Produces: `send_pending() -> int` (rows sent), Celery name `notifications.send_pending`; beat entry `"email-sweep": {"task": "notifications.send_pending", "schedule": crontab(minute="*/5")}`.

- [ ] **Step 1: Write the failing tests** (`@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")`, `mail.outbox`)

```python
def test_pending_rows_are_sent_once(self):
    # two pending rows → send_pending() == 2; len(mail.outbox) == 2; both status "sent", sent_at set
    # second call → 0; mail.outbox still 2

def test_backend_error_counts_attempts_then_fails(self):
    # patch EmailMessage.send to raise smtplib.SMTPException: attempts 1..4 stay pending, the fifth call sets failed, last_error == "SMTPException"

def test_rows_at_five_attempts_are_not_picked(self):

def test_emptied_address_is_failed_no_address(self):

def test_opted_out_after_queueing_is_not_sent(self):
    # patient row pending, patient.email_notifications = False → status failed, last_error "opted_out", no mail
    # doctor row with required=True and the doctor's switch off → sent

def test_row_claimed_by_another_run_is_skipped(self):
    # patch the per-row re-check so the row's status is "sent" when it is locked (simulate a concurrent run) → nothing sent

def test_at_most_fifty_per_run(self):
    # 55 pending → send_pending() == 50

def test_logs_hold_no_address_or_title(self):
    # assertLogs on "notifications" for a success and a failure: no record contains the email address or the title text

def test_beat_entry(self):
    self.assertEqual(settings.CELERY_BEAT_SCHEDULE["email-sweep"]["task"], "notifications.send_pending")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test notifications.tests.test_tasks`
Expected: failures (stub returns 0).

- [ ] **Step 3: Implement `send_pending`**

List up to 50 ids of `pending` rows with `attempts < 5`, oldest first (no lock). For each id, in its own `transaction.atomic()`: `select_for_update(skip_locked=True).filter(pk=id, status="pending").select_related("recipient").first()`; skip if None (another run has it or sent it). Then: empty address → `failed`/`no_address`; switch off and not `required` → `failed`/`opted_out`; else `build_message(row).send()` → `sent`, `sent_at=now`; on exception increment `attempts`, `last_error = type(exc).__name__[:64]`, `failed` when attempts reaches 5. Log one line per row with id and status (and exception type on failure). Return the number sent. Module logger `logging.getLogger("notifications")`.

- [ ] **Step 4: Run the tests**

Run: `../.venv/Scripts/python.exe manage.py test notifications core`
Expected: all pass (core includes the existing beat-schedule test).

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/notifications/tasks.py backend/django_app/notifications/tests/test_tasks.py backend/django_app/core/settings.py
git commit -m "feat(notifications): send pending emails with retries and a 5-minute sweep"
```

---

### Task 5: Unsubscribe pages and preferences API

**Files:**
- Create: `backend/django_app/notifications/views.py`, `notifications/serializers.py`, `notifications/urls.py`
- Modify: `backend/django_app/core/urls.py` (include), `backend/django_app/core/api_schema.py` (`ALLOWED_OPERATIONS`), regenerated `frontend/lib/api/schema/django.json` and `frontend/lib/api/django.d.ts`, `backend/README.md` (email settings section)
- Test: `backend/django_app/notifications/tests/test_views.py`

**Interfaces:**
- Consumes: Task 1 fields, Task 2 `read_token`, `make_token`, `TEXT`.
- Produces: `GET /api/v1/notifications/unsubscribe?token=` (HTML page with a POST form), `POST /api/v1/notifications/unsubscribe` (token in query or form field `token`; turns the switch off), `GET/PATCH /api/v1/me/notifications` → `{"email_notifications": bool, "preferred_language": "en"|"fr"|"ar", "has_email": bool}`; serializer name `NotificationPreferences` in the schema.

- [ ] **Step 1: Write the failing tests**

```python
def test_get_shows_button_and_changes_nothing(self):
    r = self.client.get(url, {"token": make_token(u.pk)})
    self.assertEqual(r.status_code, 200); self.assertContains(r, TEXT["page_button"]["en"])
    u.refresh_from_db(); self.assertTrue(u.email_notifications)

def test_post_turns_email_off(self):
    r = self.client.post(url, {"token": make_token(u.pk)})   # no login, no CSRF token (Client(enforce_csrf_checks=True))
    self.assertEqual(r.status_code, 200); u.refresh_from_db(); self.assertFalse(u.email_notifications)

def test_one_click_post_with_token_in_query(self):
    # POST to f"{url}?token=..." with body "List-Unsubscribe=One-Click" → switch off

def test_forged_or_expired_token_is_400_and_changes_nothing(self):

def test_arabic_page_is_rtl(self):
    # user preferred_language "ar" → response contains 'dir="rtl"' and the Arabic button text

def test_preferences_get_and_patch(self):
    # logged-in user: GET returns the three fields (has_email from user.email);
    # PATCH {"email_notifications": false, "preferred_language": "fr"} saves both; has_email is read-only

def test_preferences_invalid_language_is_400(self):
def test_preferences_anonymous_is_401(self):
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test notifications.tests.test_views`
Expected: 404s / import errors.

- [ ] **Step 3: Implement**

Unsubscribe: a plain Django class view, `csrf_exempt`, no authentication. GET with a valid token renders a minimal HTML page (`<html lang=".." dir="rtl" when ar>`, the `page_button` text in a `<form method="post">` with a hidden `token`); invalid → 400 with `page_invalid` in all three languages. POST reads the token from the query string or the form field, sets `email_notifications=False` with `update_fields`, returns the `page_done` page; invalid → 400. Pages are built with `django.utils.html.format_html` (escaped). Preferences: a DRF `APIView` (default JWT cookie authentication and `IsAuthenticated`) with `NotificationPreferencesSerializer` (`ModelSerializer` on `User`, fields `email_notifications`, `preferred_language`, plus read-only `has_email`), `extend_schema` declared like the other schema'd views. Add `("GET", "/api/v1/me/notifications")` and `("PATCH", "/api/v1/me/notifications")` to `ALLOWED_OPERATIONS` (the unsubscribe routes stay out: the frontend never calls them). Run `make api-schema` from the repo root and commit the regenerated files. `backend/README.md`: a short "Email notifications" section listing the variables, the console fallback and the SPF/DKIM note.

- [ ] **Step 4: Run tests and the schema check**

Run: `../.venv/Scripts/python.exe manage.py test notifications core` then from the repo root `make api-schema` and `git diff --exit-code frontend/lib/api` after committing.
Expected: tests pass; schema regenerated with the two operations, no further drift.

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/notifications backend/django_app/core/urls.py backend/django_app/core/api_schema.py frontend/lib/api backend/README.md
git commit -m "feat(notifications): unsubscribe pages and notification preferences API"
```

---

### Task 6: Settings card, language sync and docs

**Files:**
- Create: `frontend/lib/notifications-api.ts`, `frontend/lib/queries/notifications.ts`, `frontend/lib/queries/notifications.test.ts`, `frontend/lib/language-sync.ts`, `frontend/lib/language-sync.test.ts`, `frontend/components/settings/notifications-card.tsx`, `frontend/components/layout/language-sync.tsx`
- Modify: `frontend/lib/queries/keys.ts` (`notificationKeys`), `frontend/app/[locale]/dashboard/settings/page.tsx` (render the card after `PrivacyConsentCard`), `frontend/app/[locale]/dashboard/layout.tsx` (render `<LanguageSync />` inside `AuthGuard`), `frontend/messages/{en,fr,ar}.json` (`settings.notifications.*`), `AGENTS.md` ("Where things are going" bullet)

**Interfaces:**
- Consumes: Task 5 API and generated type `components['schemas']['NotificationPreferences']`.
- Produces: `getNotificationPrefs()`, `patchNotificationPrefs(body: Partial<{email_notifications: boolean; preferred_language: string}>)` (via `djangoApi` and `unwrap`, like `lib/consent-api.ts`); `notificationKeys.prefs(userId)`; `notificationPrefsQueryOptions(userId)`, `updateNotificationPrefsOptions(client, userId)`, `useNotificationPrefs(userId)`, `useUpdateNotificationPrefs(userId)`; `shouldSyncLanguage(stored: string | undefined, locale: string): boolean`.

- [ ] **Step 1: Write the failing tests** (Vitest runs in `node`; components are not rendered, so test the options and the pure helper)

```ts
describe('notificationKeys', () => {
  it('includes the user id', () => expect(notificationKeys.prefs('7')).toEqual(['notification-prefs', '7']))
})
describe('updateNotificationPrefsOptions', () => {
  it('stores the server reply in the cache', async () => {
    // mock patchNotificationPrefs to resolve {email_notifications:false, preferred_language:'fr', has_email:true};
    // run mutationFn + onSuccess; client.getQueryData(notificationKeys.prefs('7')) equals the reply
  })
})
describe('shouldSyncLanguage', () => {
  it('syncs when the stored language differs', () => expect(shouldSyncLanguage('en', 'ar')).toBe(true))
  it('does not sync when equal', () => expect(shouldSyncLanguage('fr', 'fr')).toBe(false))
  it('does not sync before the prefs load', () => expect(shouldSyncLanguage(undefined, 'fr')).toBe(false))
  it('ignores an unknown locale', () => expect(shouldSyncLanguage('en', 'de')).toBe(false))
})
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd frontend && pnpm test -- notifications language-sync`
Expected: failures (modules missing).

- [ ] **Step 3: Implement**

Card (pattern of `privacy-consent-card.tsx`, `Card` + `Switch`): title, description, the switch labelled `emailLabel`; disabled with `noEmail` text when `has_email` is false; for role `doctor` a muted `doctorNote` line. `LanguageSync`: a client component that reads the prefs with `useNotificationPrefs(user.id)` and, when `shouldSyncLanguage(prefs?.preferred_language, useLocale())`, calls the mutation once per locale value (guard with a ref). Copy:

| key | en | fr | ar |
|---|---|---|---|
| title | Notifications | Notifications | الإشعارات |
| description | Get an email when Sanadi sends you an important message. Emails show only the type of message, never details. | Recevez un e-mail quand Sanadi vous envoie un message important. Les e-mails n'indiquent que le type de message, jamais les détails. | استلم بريدًا إلكترونيًا عندما يرسل لك Sanadi رسالة مهمة. لا تعرض الرسائل سوى نوع الرسالة، دون أي تفاصيل. |
| emailLabel | Email notifications | Notifications par e-mail | إشعارات البريد الإلكتروني |
| noEmail | Add an email address to your account to receive emails. | Ajoutez une adresse e-mail à votre compte pour recevoir des e-mails. | أضف عنوان بريد إلكتروني إلى حسابك لتلقي الرسائل. |
| doctorNote | Crisis and review-request emails are always sent. | Les e-mails de crise et de demande d'examen sont toujours envoyés. | تُرسل دائمًا رسائل الأزمات وطلبات المراجعة. |

AGENTS.md bullet after the multilingual crisis detection bullet: `- Email notifications (gap fix B, first step: coordination messages, title only, outbox + Celery sender, unsubscribe, per-user language): implemented on branch `feat/email-notifications`; [spec](docs/superpowers/specs/2026-11-05-email-notifications-design.md), [plan](docs/superpowers/plans/2026-11-05-email-notifications.md).`

- [ ] **Step 4: Run the frontend checks**

Run: `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build`
Expected: lint 0 errors (warnings at the existing baseline), all tests pass, tsc exit 0, build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend AGENTS.md
git commit -m "feat(notifications): email settings card and language sync"
```

---

### Owner live check (after Task 6, dev stack)

1. With `EMAIL_HOST` unset, seed a crisis for a test patient (fake data) and watch the worker log: one email per recipient, in each recipient's language, title only.
2. With a real SMTP account in `backend/.env`, one email arrives in en, fr and ar; the unsubscribe button turns the settings switch off.
3. A native speaker reviews the fr and ar email and settings copy.
