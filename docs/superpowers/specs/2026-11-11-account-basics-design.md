# Account basics design

Date: 2026-11-11. Status: ready for owner review. Gap fix D (account basics). Builds on email notifications ([spec](2026-11-05-email-notifications-design.md)).

## Goal

A user who forgot their password gets back in by email, and every user manages their own name, email and password without an admin. Today login is by username and password only, the "Forgot password?" string is unused, email is optional and not unique, and `PATCH /api/v1/users/me` changes the email with no check.

**Success criteria**
- A user with a verified email resets a forgotten password from the login page in under five minutes.
- Every user can change their name, email and password from Settings.
- An email address belongs to at most one verified account.
- A reset or change of password signs out every other session and sends a notice to the verified address.
- The reset form never reveals whether an address has an account.

## What was decided and why

- **Email required and verified (owner's choice).** Required at sign-up; a verification link is sent. Rejected: required but unverified (a typo silently receives reset links); optional (users without an email stay locked out).
- **Unverified users use the app normally, with a banner (owner's choice).** Rejected: blocking login until verified (a lost email locks a patient out); a grace period (deadline and resend-from-login code).
- **Reset emails go only to a verified address.** Coordination emails keep their current rule (any address on the account), so unverified doctors still receive crisis emails.
- **Uniqueness among verified accounts only.** A unique constraint on `lower(email)` where `email_verified` is true. Existing duplicate or empty emails stay as they are, so the migration cannot fail on old data; the second account to verify a shared address is refused. Sign-up and email change also refuse an address any other account already uses.
- **One Celery task per account email; the token is built in the worker (owner's choice).** No secret is stored in the database; `acks_late` covers a crash and a few automatic retries cover a short SMTP failure. Rejected: the `EmailNotification` outbox (built around coordination runs; backoff could delay a reset link by 20 minutes); sending inside the request (an SMTP stall blocks it for up to 10 s).
- **Sign out other sessions on a password change or reset (owner's choice).** The token blacklist is already installed. After a change, the session that made it stays signed in; after a reset, every session is signed out.
- **Edit name is in scope (owner's choice), and it already exists.** The profile page (`dashboard/profile`) already edits first and last name through `PATCH users/me`; it stays the one place for the name. Its email input becomes read-only, with a link to Settings. Sign-out-everywhere as a button and account deletion are out.
- **Login stays by username.** The reset form asks for the email.

## Scope

In scope: two `User` fields and a constraint, the account email task and its plain-text content in en/fr/ar, public reset and verify endpoints, logged-in password and email endpoints, `GET /users/me` additions and removal of `email` from its PATCH, sign-up requiring email, three public pages, a Settings Account card (email and password), a read-only email on the profile page, a dashboard banner, API schema entries, docs.

Out of scope: login by email; account deletion; a "sign out everywhere" button; two-factor login; HTML email; notifying the old address on an email change; bounce handling; the rest of gap fix B (appointment and family-update emails, its own spec).

## Design

### Data (Django `users`)

- `User` gains `email_verified = BooleanField(default=False)` and `pending_email = EmailField(blank=True)`.
- `UniqueConstraint(Lower("email"), condition=Q(email_verified=True), name="unique_verified_email")`.
- One migration. Existing users get `email_verified=False`.
- A helper `email_in_use(address, *, exclude_user_id) -> bool` (case-insensitive, checks `email` and `pending_email` of every other account), used by sign-up, email change and verification.

### Tokens (`users/account_tokens.py`)

- **Verification:** `TimestampSigner(salt="users.verify-email")` signs `"<user_id>:<address>"`; valid for 3 days. Reading checks that the address is still the user's `pending_email`, or their `email` while unverified; otherwise the link is dead.
- **Reset:** Django's `PasswordResetTokenGenerator` with `PASSWORD_RESET_TIMEOUT = 3600`. The link carries `uid` (urlsafe base64 user id) and `token`. Setting the password changes the hash, which kills the link.

### Sending (`users/tasks.py`)

- Celery task `users.send_account_email(user_id, kind)`, with `kind` one of `verify`, `reset` or `password_changed`. It is `acks_late` and retries up to 3 times, 60 s apart, on SMTP or connection errors.
- The worker loads the user, builds the token and link, and sends one plain-text email in `preferred_language`, using the backend and Message-ID rule of `notifications/content.py`.
- **Addresses:**
  - `verify` goes to `pending_email` if it is set, otherwise to `email`.
  - `reset` and `password_changed` go to `email`, and only when it is verified. Otherwise the task does nothing.
- Views enqueue through `core.ai_tasks.enqueue_after_commit`. A broker error is logged, the request still succeeds, and the user can press resend.
- **Content** lives in `users/account_content.py`: a subject and body per kind and language, with no personal details beyond the link. The fr and ar text is a draft for native review.
- **Links:**
  - `{FRONTEND_PUBLIC_URL}/{lang}/verify-email?token=…`
  - `{FRONTEND_PUBLIC_URL}/{lang}/reset-password?uid=…&token=…`
  - The `password_changed` email links to `/{lang}/forgot-password`, with the line "If this wasn't you, reset your password."

### Endpoints

Public endpoints use the existing `auth` throttle scope (10/min).

| Endpoint | Body | Result |
|---|---|---|
| `POST /api/auth/password-reset/` | `{email}` | Always 202 with the same body. If a verified account matches (case-insensitive), queues `reset`. |
| `POST /api/auth/password-reset/confirm/` | `{uid, token, new_password}` | Runs the password validators and sets the password. Blacklists every outstanding refresh token for the user and queues `password_changed`. Returns 204. A bad or expired link returns 400 `invalid_link`; a weak password returns 400 with the validator messages. |
| `POST /api/auth/verify-email/` | `{token}` | Moves `pending_email` into `email` if the token is for it, then sets `email_verified`. Returns 200. If another verified account uses the address, returns 409 `email_in_use` and leaves the user unchanged. A bad or expired token returns 400 `invalid_link`. |

Logged-in endpoints are under `/api/v1/`:

| Endpoint | Body | Result |
|---|---|---|
| `POST me/password` | `{current_password, new_password}` | Sets the password and blacklists every outstanding refresh token except the one in the request's refresh cookie. Queues `password_changed` and returns 204. A wrong current password returns 400 `wrong_password`. |
| `POST me/email` | `{current_password, new_email}` | Sets `pending_email` and queues `verify` to the new address; `email` is unchanged until the link is clicked. Returns 202. A wrong password returns 400; an address used by another account returns 409 `email_in_use`; the address it already has returns 400. |
| `POST me/email/resend` | none | Queues `verify` and returns 202. Returns 400 if there is nothing to verify. Throttle scope `email_resend`, 3/hour. |

- `GET /api/v1/users/me` gains `email_verified` and `pending_email`.
- `PATCH /api/v1/users/me` ignores `email` (it is dropped from the updatable fields, so an older client that still sends it does not fail); `first_name` and `last_name` stay.
- Sign-up (`RegisterSerializer`) makes `email` required, refuses an address in use, and queues `verify` after the commit.
- All new operations are added to `core/api_schema.py` `ALLOWED_OPERATIONS` with declared serializers; `make api-schema` regenerates the frontend types.

### Frontend

- **Public pages**, styled like the login page, in en, fr and ar:
  - `/forgot-password` asks for the email and always shows the same confirmation. The login page's "Forgot password?" links here.
  - `/reset-password` reads `uid` and `token` from the query, asks for the new password twice with the sign-up requirement list, and sends the user to login on success. On `invalid_link` it shows the error and links back to `/forgot-password`.
  - `/verify-email` sends the token on load and shows one of three results: verified, link invalid or expired, or address in use.
- `frontend/lib/backend-routes.json` and the `proxy.ts` matcher are updated if a new backend prefix is needed. The `/api/auth/` prefix already exists.
- **Sign-up:** the email field becomes required.
- **Profile page:** the email input becomes read-only text with a "Change in Settings" link, and `updateUserProfile` stops sending `email`.
- **Settings Account card** (`components/settings/account-card.tsx`):
  - the email with a verified or not-verified badge, the pending address if there is one, and a resend button;
  - a change-email form (new address plus current password);
  - a change-password form (current, new and confirm).
  - Errors show inline, and a failed load shows an error state, not a silent card.
- **Dashboard banner:** shown when `email_verified` is false. It says either "Verify your email" with a resend button, or "Add an email" linking to Settings. It can be dismissed for the session.
- Data goes through TanStack Query hooks in `lib/queries/` over typed API modules. A change in the Account card invalidates the `me` query.

### Error handling

- **Expired or used links:** a clear page with the next step, which is to request a new link.
- **Broker down at enqueue:** the request succeeds, the error is logged, and resend covers it. A reset request still answers 202.
- **SMTP down:** the task retries 3 times, then logs the exception type (never the address or token) and gives up. The user can request again.
- **Race between two accounts verifying one address:** the database constraint decides, and the loser gets 409.

## Testing

- **Django:**
  - **Tokens:** a token round-trips; it fails after 3 days or 1 hour; it fails after an email change or password change.
  - **Each endpoint:** the success path and every listed error code.
  - **Reset request:** the same response for a verified address, an unverified one and an unknown one, with mail sent only for the verified one.
  - **Verification conflict:** returns 409.
  - **Constraint:** two verified accounts with the same address in different case are refused.
  - **Sign-out:** after a reset, all refresh tokens are blacklisted; after a change, all but the current one are.
  - **PATCH `users/me`:** a request carrying `email` saves the name and leaves the email unchanged.
  - **Sign-up:** requires an email and queues `verify`.
  - **Task:**
    - it sends nothing to an unverified address for `reset`;
    - it retries on an SMTP error;
    - the body carries the right link and language for each kind.
- **Frontend:**
  - Vitest on the query options and pure helpers: the banner rule, and the reset page reading the query.
  - The existing lint, tsc and build.
- **Contract:** the schema check catches a stale schema.

## Review focus

- A reset link used twice, or after a later password change, must fail.
- A token for an old `pending_email` must not verify a later, different one.
- `lower(email)` uniqueness must hold against the frontend sending mixed case.
- The reset endpoint's response time and body must not differ between known and unknown addresses enough to matter. The send happens in the worker, so the view does the same work.
- Removing `email` from PATCH `users/me` must not break existing frontend callers.

## Rollout

- Run `migrate`.
- Existing users see the banner, add or verify their email in Settings, and only then can reset by email.
- The owner sets up SMTP (see the email notifications spec) before telling users about reset.
- The fr and ar copy needs native review.
