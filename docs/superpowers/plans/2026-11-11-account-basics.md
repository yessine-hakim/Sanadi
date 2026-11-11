# Account Basics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Verified email, password reset by email, and change password and email from Settings, with other sessions signed out on a password change.

**Architecture:**
- Django `users` gains two fields and a partial unique constraint.
- Account emails are sent by one Celery task, `users.send_account_email(user_id, kind)`, which builds its token in the worker, so nothing secret is stored.
- Public endpoints sit under `/api/auth/`, logged-in ones under `/api/v1/me/`.
- The frontend adds three public pages, a Settings Account card and a dashboard banner.

**Tech Stack:**
- Django 5, DRF, simplejwt with its token blacklist, Celery.
- Next.js 16, next-intl, TanStack Query, Vitest in the node environment.

**Spec:** `docs/superpowers/specs/2026-11-11-account-basics-design.md`

## Global Constraints

- **New fields:** `User.email_verified = BooleanField(default=False)` and `User.pending_email = EmailField(blank=True)`.
- **Constraint:** `UniqueConstraint(Lower("email"), condition=Q(email_verified=True), name="unique_verified_email")`.
- **Verification token:** `TimestampSigner(salt="users.verify-email")` over `"<user_id>:<address>"`, with `max_age` 3 days (`3 * 24 * 3600`).
- **Reset token:** Django `PasswordResetTokenGenerator`, with `PASSWORD_RESET_TIMEOUT = 3600` in settings.
- **Task:** `users.send_account_email(user_id: int, kind: str)`. `kind` is one of `"verify"`, `"reset"` or `"password_changed"`.
  - It uses `acks_late=True`.
  - It retries up to 3 times, 60 s apart, on SMTP or connection errors.
- **Addresses:**
  - `verify` goes to `pending_email` if set, otherwise to `email`.
  - `reset` and `password_changed` go to `email`, and only when `email_verified`; otherwise the task does nothing.
- **Links:**
  - `{FRONTEND_PUBLIC_URL}/{lang}/verify-email?token=…`
  - `{FRONTEND_PUBLIC_URL}/{lang}/reset-password?uid=…&token=…`
  - The `password_changed` email links to `{FRONTEND_PUBLIC_URL}/{lang}/forgot-password`.
- **Throttles:**
  - Public endpoints use `throttle_scope = "auth"` (10/min, existing).
  - `me/email/resend` uses the new scope `email_resend`, at `"3/hour"`.
- **Error codes** go in the response body as `{"code": "<code>"}` and are among `invalid_link`, `email_in_use` and `wrong_password`. A weak password returns DRF's usual `{"new_password": [...]}`.
- **Status codes:**

  | Endpoint | Success |
  |---|---|
  | reset request | 202, with the same body every time |
  | reset confirm | 204 |
  | verify-email | 200 |
  | `me/password` | 204 |
  | `me/email` | 202 |
  | `me/email/resend` | 202 |

  An address in use returns 409. A bad link, wrong password or nothing to verify returns 400.
- **Enqueuing:** views enqueue only through `core.ai_tasks.enqueue_after_commit`.
- **Logs:** never log an address or a token; log the exception type only.
- **Copy:** fr and ar text is marked as a draft for native review, like `notifications/content.py`.
- **Message-ID:** emails take the sender's domain, the same rule as `notifications/content.py` `build_message`. Reuse that logic; don't copy it.
- **Commits:** no AI attribution trailers (repository rule).

## Review Focus

1. A reset link used twice, or used after a later password change, must fail (Task 2 test `test_reset_token_dies_after_password_change`, Task 3 test `test_confirm_twice_second_is_400`).
2. A verification token issued for an old `pending_email` must not verify a newer one (Task 2 test `test_verify_token_dead_after_pending_change`).
3. Mixed-case addresses must collide: `A@x.com` and `a@x.com` (Task 1 test `test_constraint_is_case_insensitive`, Task 4 test `test_change_email_mixed_case_in_use_is_409`).
4. A reset request for an unknown, unverified or verified address returns an identical status and body (Task 3 test `test_reset_request_same_response_for_all`).
5. The profile page still sends `email` in PATCH `users/me`; saving must still succeed and leave the email unchanged (Task 4 test `test_patch_me_ignores_email`).

---

### Task 1: Data model, uniqueness helper, settings

**Files:**
- Modify: `backend/django_app/users/models.py` (the `User` class)
- Create: `backend/django_app/users/migrations/0011_user_email_verified_pending_email.py` (via `makemigrations users`)
- Create: `backend/django_app/users/accounts.py`
- Modify: `backend/django_app/core/settings.py` (add `PASSWORD_RESET_TIMEOUT = 3600`, and add `"email_resend": "3/hour"` to `DEFAULT_THROTTLE_RATES`)
- Test: `backend/django_app/users/tests/test_accounts.py`

**Interfaces:**
- Produces:
  - `users.accounts.email_in_use(address: str, *, exclude_user_id: int | None = None) -> bool`. It is case-insensitive and true when any other user has the address as `email` or `pending_email`. An empty address returns False.
  - The model fields and constraint from Global Constraints.

- [ ] **Step 1: Write the failing tests**

```python
class EmailInUseTests(TestCase):
    def test_constraint_is_case_insensitive(self):
        make_user("a", email="A@x.com", email_verified=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_user("b", email="a@x.com", email_verified=True)

    def test_unverified_duplicates_allowed(self):
        make_user("a", email="a@x.com"); make_user("b", email="a@x.com")  # no error

    def test_email_in_use_checks_email_and_pending(self):
        u = make_user("a", email="a@x.com", pending_email="new@x.com")
        self.assertTrue(email_in_use("A@X.com"))
        self.assertTrue(email_in_use("NEW@x.com"))
        self.assertFalse(email_in_use("a@x.com", exclude_user_id=u.pk))
        self.assertFalse(email_in_use(""))

    def test_settings(self):
        self.assertEqual(settings.PASSWORD_RESET_TIMEOUT, 3600)
        self.assertEqual(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["email_resend"], "3/hour")
```

`make_user` is a local helper that calls `User.objects.create_user(username, password="x-Strong-pass-1", **fields)`.

- [ ] **Step 2: Run it and watch it fail**
  - Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test users.tests.test_accounts`
  - Expected: errors (the import of `users.accounts` fails, or the fields are missing).
- [ ] **Step 3: Implement**
  - Add the fields and the `Meta.constraints` entry.
  - Run `makemigrations users`. The migration must be additive only.
  - Write `email_in_use` with `Q(email__iexact=a) | Q(pending_email__iexact=a)`, excluding `pk=exclude_user_id`.
  - Add the two settings.
- [ ] **Step 4: Run it and watch it pass**
  - Run the same command, plus `manage.py makemigrations --check --dry-run`.
  - Expected: the tests pass and no changes are detected.
- [ ] **Step 5: Commit**
  - Message: `feat(users): email_verified, pending_email, verified-email uniqueness`

### Task 2: Tokens, email content, the send task

**Files:**
- Create: `backend/django_app/users/account_tokens.py`
- Create: `backend/django_app/users/account_content.py`
- Create: `backend/django_app/users/tasks.py`
- Modify: `backend/django_app/notifications/content.py`. Extract the Message-ID domain logic into `message_id() -> str` and use it in `build_message`; its behaviour must not change.
- Test: `backend/django_app/users/tests/test_account_email.py`

**Interfaces:**
- Consumes: the Task 1 fields.
- Produces:
  - `make_verify_token(user) -> str`, which signs the user's current target address (`pending_email` or `email`).
  - `read_verify_token(token: str) -> tuple[User, str] | None`. It returns the user and address only while the address is still `pending_email`, or is `email` with `email_verified` False. Otherwise, or after 3 days, it returns None.
  - `make_reset_link_params(user) -> dict` with keys `uid` and `token`.
  - `read_reset_params(uid: str, token: str) -> User | None`.
  - `users.account_content.build_account_email(user, kind: str, to: str) -> EmailMessage`.
  - Celery task `users.tasks.send_account_email(user_id: int, kind: str) -> None`, with the name `users.send_account_email`.

- [ ] **Step 1: Write the failing tests**
  - Use `@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")` and call the task synchronously with `send_account_email(u.pk, kind)`.

```python
def test_verify_token_round_trip(self): ...  # read_verify_token(make_verify_token(u)) == (u, u.email)
def test_verify_token_expires_after_3_days(self): ...  # patch time.time +3d+1s → None
def test_verify_token_dead_after_pending_change(self):
    u.pending_email = "one@x.com"; u.save(); t = make_verify_token(u)
    u.pending_email = "two@x.com"; u.save()
    self.assertIsNone(read_verify_token(t))
def test_reset_token_dies_after_password_change(self):
    p = make_reset_link_params(u); u.set_password("Another-pass-9"); u.save()
    self.assertIsNone(read_reset_params(p["uid"], p["token"]))
def test_reset_sends_only_to_verified(self):
    send_account_email(unverified.pk, "reset"); self.assertEqual(len(mail.outbox), 0)
    send_account_email(verified.pk, "reset"); self.assertEqual(mail.outbox[0].to, [verified.email])
def test_verify_goes_to_pending_email(self): ...  # to == [u.pending_email]
def test_body_has_link_and_language(self):
    u.preferred_language = "fr"; ...; send_account_email(u.pk, "verify")
    body = mail.outbox[0].body
    self.assertIn(f"{settings.FRONTEND_PUBLIC_URL}/fr/verify-email?token=", body)
def test_password_changed_links_to_forgot(self): ...  # "/en/forgot-password" in body
def test_retries_on_smtp_error(self):
    # patch EmailMessage.send → SMTPException; assert send_account_email.retry is called (mock it)
def test_no_address_or_token_in_logs(self):  # assertLogs("users"): the address is absent from the output
```

- [ ] **Step 2: Run them and watch them fail**
  - Run: `manage.py test users.tests.test_account_email notifications`
  - Expected: the new tests fail on the import. The notifications tests still pass.
- [ ] **Step 3: Implement**
  - Tokens:
    - Use the signer from Global Constraints.
    - `uid` is `urlsafe_base64_encode(force_bytes(pk))`, and the reset token comes from `default_token_generator`.
    - Reading returns None on `BadSignature`, `ValueError` or a missing user.
  - Content:
    - One dict per kind, each with `subject` and `body` lines in en, fr and ar, ending with the link.
    - Mark fr and ar with `# fr and ar are a draft for native review.`
    - Use `message_id()`.
  - Task:
    - Use `@shared_task(name="users.send_account_email", bind=True, acks_late=True, max_retries=3, default_retry_delay=60)`.
    - Load the user, pick the address by Global Constraints, and return quietly if there is none.
    - Send. On a connection-level or SMTP error, log the type, then call `raise self.retry(exc=exc)`.
- [ ] **Step 4: Run them and watch them pass**
  - Run the same command. Expected: everything passes.
- [ ] **Step 5: Commit**
  - Message: `feat(users): account email tokens, content and send task`

### Task 3: Public endpoints and sign-up

**Files:**
- Create: `backend/django_app/users/account_views.py`
- Create: `backend/django_app/users/sessions.py`
- Modify:
  - `backend/django_app/core/urls.py` (three `api/auth/` paths)
  - `backend/django_app/core/auth_views.py`. `RegisterSerializer` makes `email` required and refuses an address in use; the view queues `verify` after the commit.
- Test:
  - `backend/django_app/users/tests/test_account_public.py`
  - `backend/django_app/core/tests/test_register.py` (extend it)

**Interfaces:**
- Consumes:
  - Task 1: `email_in_use`.
  - Task 2: `read_reset_params`, `read_verify_token` and `send_account_email`.
- Produces:
  - `users.sessions.revoke_refresh_tokens(user, *, keep_jti: str | None = None) -> int`. It blacklists every `OutstandingToken` of the user except `keep_jti`, and returns the count.
  - Routes:
    - `POST /api/auth/password-reset/` (name `password-reset`)
    - `POST /api/auth/password-reset/confirm/` (name `password-reset-confirm`)
    - `POST /api/auth/verify-email/` (name `verify-email`)
  - Each view has `authentication_classes = []`, `permission_classes = []` and the `auth` throttle.

- [ ] **Step 1: Write the failing tests**
  - Patch `users.account_views.enqueue_after_commit` and assert its calls. Use `self.captureOnCommitCallbacks(execute=True)` where on-commit matters.

```python
def test_reset_request_same_response_for_all(self):
    rs = [self.client.post(URL, {"email": e}, content_type="application/json")
          for e in ("verified@x.com", "unverified@x.com", "nobody@x.com")]
    self.assertEqual({r.status_code for r in rs}, {202})
    self.assertEqual(len({r.content for r in rs}), 1)
    # enqueue called once, for the verified user, kind "reset"
def test_reset_request_case_insensitive(self): ...  # "VERIFIED@x.com" queues it
def test_confirm_sets_password_revokes_and_notifies(self):
    # two OutstandingTokens for the user → both blacklisted; enqueue(..., kind="password_changed"); 204
def test_confirm_twice_second_is_400(self): ...  # body {"code": "invalid_link"}
def test_confirm_weak_password_is_400_with_field_errors(self): ...  # "new_password" in json
def test_verify_sets_verified(self): ...  # 200, email_verified True
def test_verify_moves_pending_into_email(self): ...  # email == old pending, pending_email == ""
def test_verify_conflict_is_409_and_user_unchanged(self): ...  # another verified user holds it
def test_verify_bad_token_is_400(self): ...
# test_register.py
def test_register_requires_email(self): ...  # 400 with "email"
def test_register_refuses_email_in_use(self): ...  # 400 with "email"
def test_register_queues_verify(self): ...  # enqueue called with kind "verify"
```

- [ ] **Step 2: Run them and watch them fail**
  - Run: `manage.py test users.tests.test_account_public core.tests.test_register`
  - Expected: the new tests fail (404 or a missing import).
- [ ] **Step 3: Implement**
  - Use serializers with `serializers.EmailField` and `CharField`, and run `validate_password(new_password, user)` on the confirm path.
  - Verification runs inside `transaction.atomic()`. Catch `IntegrityError` from the constraint, return 409 for it, and use `email_in_use` before saving too.
  - The reset request lowercases the address for the lookup, filtering `email__iexact=…, email_verified=True`. It always returns `Response({"detail": "If the address is verified, a link was sent."}, status=202)`.
  - `revoke_refresh_tokens` uses `BlacklistedToken.objects.get_or_create(token=t)` for each outstanding token.
- [ ] **Step 4: Run them and watch them pass**
  - Run the same command and the whole `core` suite. Expected: everything passes.
- [ ] **Step 5: Commit**
  - Message: `feat(users): password reset, email verification and sign-up email rules`

### Task 4: Logged-in endpoints, me changes, API schema

**Files:**
- Modify:
  - `backend/django_app/users/account_views.py` (three views)
  - `backend/django_app/core/urls.py` (`path("api/v1/", include("users.urls"))`)
  - `backend/django_app/documents/views.py`:
    - `MeView.get` adds `email_verified` and `pending_email`.
    - `MeView.patch` removes `"email"` from `user_updatable`.
  - `backend/django_app/documents/api_schemas.py` (the two fields on `MeSerializer`)
  - `backend/django_app/core/api_schema.py` (`ALLOWED_OPERATIONS` gains the six new operations)
  - `frontend/lib/api/schema/django.json` and `frontend/lib/api/django.d.ts` (regenerated)
- Create: `backend/django_app/users/urls.py`
- Test:
  - `backend/django_app/users/tests/test_account_me.py`
  - `core/tests/test_api_schema.py` (only if it pins the operation count)

**Interfaces:**
- Consumes:
  - Task 3: `revoke_refresh_tokens`.
  - Task 2: `send_account_email`.
  - Task 1: `email_in_use`.
- Produces:
  - Routes:
    - `POST /api/v1/me/password` (name `me-password`)
    - `POST /api/v1/me/email` (name `me-email`)
    - `POST /api/v1/me/email/resend` (name `me-email-resend`, throttle scope `email_resend`)
  - Schema components: `PasswordChangeRequest`, `EmailChangeRequest`, `PasswordResetRequest`, `PasswordResetConfirmRequest` and `VerifyEmailRequest`, plus `email_verified: boolean` and `pending_email: string` on `Me`. The frontend in Tasks 5 and 6 uses these.

- [ ] **Step 1: Write the failing tests**

```python
def test_change_password_keeps_current_session(self):
    # log in via /api/auth/token/ (cookie set), create one more OutstandingToken
    # POST me/password → 204; the other token is blacklisted, the cookie's token is not
    # enqueue(..., kind="password_changed")
def test_change_password_wrong_current_is_400(self): ...  # {"code": "wrong_password"}
def test_change_email_sets_pending_and_queues_verify(self): ...  # 202, email unchanged, pending set
def test_change_email_mixed_case_in_use_is_409(self): ...  # other user has "Taken@x.com"; send "taken@X.com"
def test_change_email_same_address_is_400(self): ...
def test_resend_nothing_to_verify_is_400(self): ...  # verified, no pending
def test_resend_throttled_after_3(self): ...  # 4th within the hour → 429
def test_me_get_has_verification_fields(self): ...
def test_patch_me_ignores_email(self):
    r = self.client.patch(ME, {"first_name": "New", "email": "evil@x.com"}, content_type="application/json")
    # 200; first_name saved; email unchanged
def test_anonymous_is_401(self): ...  # all three endpoints
```

- [ ] **Step 2: Run them and watch them fail**
  - Run: `manage.py test users.tests.test_account_me`
  - Expected: they fail.
- [ ] **Step 3: Implement**
  - The current refresh token's `jti` comes from `RefreshToken(request.COOKIES[settings.SIMPLE_JWT.get("REFRESH_COOKIE", "refresh_token")])["jti"]`. On `KeyError` or `TokenError`, pass `keep_jti=None`.
  - Add `@extend_schema` with request serializers to all six new views, so the public ones get schema entries too.
  - Then run `make api-schema` from the repository root.
- [ ] **Step 4: Run them and watch them pass**
  - Run: `manage.py test users core documents`
  - Then run `git diff --stat frontend/lib/api/schema`. Expected: the tests pass and the schema shows the new operations.
- [ ] **Step 5: Commit**
  - Message: `feat(users): change password and email; me verification fields; API schema`

### Task 5: Frontend API module, queries, public pages

**Files:**
- Create:
  - `frontend/lib/account-api.ts`
  - `frontend/lib/queries/account.ts` and `frontend/lib/queries/account.test.ts`
  - `frontend/lib/account-links.ts` and `frontend/lib/account-links.test.ts`
  - `frontend/app/[locale]/forgot-password/page.tsx`
  - `frontend/app/[locale]/reset-password/page.tsx`
  - `frontend/app/[locale]/verify-email/page.tsx`
- Modify:
  - `frontend/app/[locale]/login/page.tsx`. The existing `t('forgotPassword')` becomes a link to `/forgot-password` beside the password label.
  - `frontend/messages/{en,fr,ar}.json` (new `account` namespace)

**Interfaces:**
- Consumes: the Task 4 schema types and paths.
- Produces:
  - `account-api.ts` exports:
    - `requestPasswordReset(email)`
    - `confirmPasswordReset({uid, token, new_password})`
    - `verifyEmail(token)`
    - `changePassword({current_password, new_password})`
    - `changeEmail({current_password, new_email})`
    - `resendVerification()`

    All of them go through `djangoApi` and `unwrap`.
  - `queries/account.ts` exports:
    - `changePasswordOptions(client)`
    - `changeEmailOptions(client)`
    - `resendVerificationOptions(client)`

    These are mutation options; a change-email success calls `client.invalidateQueries`.
  - `account-links.ts` exports:
    - `readResetParams(search: URLSearchParams): {uid: string, token: string} | null`
    - `errorCode(err: unknown): string | null`, which reads `code` from an `unwrap` error's body.

- [ ] **Step 1: Write the failing Vitest tests**
  - `readResetParams` returns null when `uid` or `token` is missing or empty.
  - `errorCode` returns `"invalid_link"` for an error whose message body is `{"code":"invalid_link"}`, and null for other errors.
  - The mutation options call the right API function.
  - Model these on `lib/queries/notifications.test.ts`.
- [ ] **Step 2: Run them and watch them fail**
  - Run: `cd frontend && pnpm test -- account`
  - Expected: they fail on the import.
- [ ] **Step 3: Implement the module, the helpers and the three pages**
  - Style the pages like `login/page.tsx`.
  - forgot-password always shows the same confirmation after submit.
  - reset-password shows the error with a link back to forgot-password on `invalid_link`, field errors for a weak password, and on success sends the user to `/login`.
  - verify-email sends once on mount (guard against React's double effect with a ref) and shows verified, invalid link or address in use.
  - Add every string in en, fr and ar.
- [ ] **Step 4: Verify**
  - Run: `pnpm test && pnpm lint && pnpm exec tsc --noEmit`
  - Expected: the tests pass, 0 lint errors and 0 tsc errors.
- [ ] **Step 5: Commit**
  - Message: `feat(frontend): forgot, reset and verify-email pages`

### Task 6: Settings Account card, profile email, banner, docs

**Files:**
- Create:
  - `frontend/components/settings/account-card.tsx`
  - `frontend/components/layout/verify-email-banner.tsx`
  - `frontend/lib/verify-banner.ts` and `frontend/lib/verify-banner.test.ts`
- Modify:
  - `frontend/app/[locale]/dashboard/settings/page.tsx` (render `<AccountCard />` first)
  - `frontend/app/[locale]/dashboard/layout.tsx` (render the banner above `{children}`)
  - `frontend/lib/auth.ts`. `AuthUser` gains `email_verified?: boolean` and `pending_email?: string`, mapped from `users/me`. `updateUserProfile` no longer sends `email`.
  - `frontend/app/[locale]/dashboard/profile/page.tsx` (the email becomes read-only text with a "Change in Settings" link to `/dashboard/settings`)
  - `frontend/messages/{en,fr,ar}.json`
  - `AGENTS.md` (roadmap entry: account basics implemented on branch `feat/account-basics`, with spec and plan links)
  - `backend/README.md` (one paragraph on the account emails and `PASSWORD_RESET_TIMEOUT`)

**Interfaces:**
- Consumes:
  - Task 5: the mutation options and `errorCode`.
  - `useAuth()` from `components/auth-context.tsx`, for `user` and `refreshUser`.
- Produces: `bannerState(user: Pick<AuthUser, "email" | "email_verified"> | null): "none" | "add" | "verify"`.

- [ ] **Step 1: Write the failing Vitest tests**
  - `bannerState(null)` is `"none"`.
  - A verified user gives `"none"`.
  - An empty email gives `"add"`.
  - An unverified email gives `"verify"`.
- [ ] **Step 2: Run them and watch them fail**
  - Run: `pnpm test -- verify-banner`
  - Expected: they fail.
- [ ] **Step 3: Implement**
  - The card shows the email with a verified or not-verified badge, the pending address and resend, the change-email form, and the change-password form.
  - Errors show inline through `errorCode`: `wrong_password`, `email_in_use`, and 429 as "try again later".
  - After a success it calls `refreshUser({ silent: true })`.
  - The banner uses `bannerState(useAuth().user)`. Its dismiss state is held in `sessionStorage` inside try/catch. "verify" offers resend, and "add" links to Settings.
- [ ] **Step 4: Verify**
  - Run: `pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build`
  - Expected: 0 lint errors, the tests pass, 0 tsc errors and the build succeeds.
- [ ] **Step 5: Commit**
  - Message: `feat(frontend): account settings card, verify banner, read-only profile email; docs`
