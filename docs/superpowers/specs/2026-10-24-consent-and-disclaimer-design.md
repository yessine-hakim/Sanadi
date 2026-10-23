# Consent and medical disclaimer: recorded, enforced, withdrawable

Date: 2026-10-24 · Status: approved design, not implemented

Sub-project C of the gap fixes (A crisis loop closure, implemented; B notifications; C consent and disclaimer; D account basics). Prioritised for a jury demo: the jury should see consent given, see it change what the app does, and see it withdrawn.

## Goal

Sanadi processes health data, documents, meal photos, camera frames and voice with AI, and records no consent. Only the meal scanner carries a disclaimer. This sub-project makes consent explicit, versioned and enforced, and labels every AI output as information, not a diagnosis.

**Success criteria**
- A patient cannot use any AI feature until they accept the current consent version; doctors and caregivers cannot use the app until they acknowledge the current professional terms.
- Camera emotion detection and voice transcription work only for patients who opted in to each.
- Withdrawing AI consent stops AI processing for that patient at once, in both backends, and returns them to the consent screen.
- Every grant and withdrawal is kept (append-only) with its version and time, and the user can see their history.
- Every screen that shows AI output carries the same disclaimer line, in English, French and Arabic.

## Decisions (from the owner)

- **Recorded and enforced, camera and voice opt-in.** Rejected: record only; per-feature consent for every AI feature.
- **Patients consent; doctors and caregivers acknowledge professional terms.** Rejected: patients only; one form for everyone.
- **Withdrawing AI consent sends the patient back to the consent screen** and both backends refuse AI processing until they accept again. Stored data stays (deletion is sub-project D). Rejected: keep the app usable without AI; no in-app withdrawal.
- **Append-only consent log in a new Django `consent` app, checked by FastAPI on every request.** Rejected: booleans on the profile (no history or version); a JWT claim (withdrawal waits for token expiry).

## Assumptions (not asked; confirm in review)

- Version string `2026-10-v1`. Bumping `CURRENT_VERSION` in `consent/policy.py` re-asks everyone for the required kinds; camera and voice opt-ins are kept across versions.
- The consent text is plain language written by us, not legal counsel. It lives in the frontend message files tagged with the version; the backend stores only the version string.
- Demo accounts made by `generate_synthetic_datasets` get current consent so the demo is not stopped at the gate; a new signup shows the gate on stage.
- Admin and superuser accounts (no `role`) are not gated.

## Current state (2026-10-24)

- `core/auth_views.RegisterSerializer` records no consent. Signup pings FastAPI `/monitoring/internal/refresh-tier/{id}` best-effort.
- `/api/v1/users/me` (`documents.views.MeView`, `documents.api_schemas.MeSerializer`) returns the profile.
- AI work starts in FastAPI routes called by the browser (psychology, nutrition, screening, clinic) or in FastAPI internal routes called by Django: `refresh-tier` (signup, `RefreshRiskView`), document extraction (`documents.tasks.process_upload`), wellness generation (`nutrition.tasks`), coordination compose (`coordination.compose`, which already falls back to templates on any error).
- FastAPI's patient-access chokepoint `core/patient_access.assert_patient_access` also guards plain reads, so it is not the place for a consent check.
- The only disclaimer is `nutrition.scannerDisclaimer` on the meal scanner.

## Design

### Data (`consent` app)

`ConsentRecord`, append-only (no update or delete in code or admin, as `audit.AuditEvent`):

| Field | Type |
|---|---|
| `user` | FK user, CASCADE |
| `kind` | char: `ai_processing`, `camera`, `voice`, `professional_terms` |
| `version` | char(32) |
| `granted` | bool |
| `created_at` | datetime, auto |

Index `(user, kind, created_at)`.

`consent/policy.py`:
- `CURRENT_VERSION = "2026-10-v1"`
- `REQUIRED = {"patient": ("ai_processing",), "doctor": ("professional_terms",), "caregiver": ("professional_terms",)}`
- `OPTIONAL = {"patient": ("camera", "voice")}`
- `state(user) -> dict[kind, ConsentRecord | None]`: latest row per kind.
- `has(user_id, kind) -> bool`: latest row granted; for a required kind, also `version == CURRENT_VERSION`.
- `required_ok(user) -> bool`: every required kind for the user's role passes `has`. Users with no role in `REQUIRED` pass.

### API (Django)

- `GET /api/v1/consent` (any authenticated user): `{version, required_ok, kinds: {<kind>: {granted, version, at} | null} for the role's kinds, history: [{kind, granted, version, at}] (newest first, at most 20)}`.
- `POST /api/v1/consent` body `{"grants": {<kind>: bool}}`:
  - Kinds outside the role's `REQUIRED` + `OPTIONAL` → 400.
  - Granting `camera` or `voice` while `ai_processing` is not (and is not being granted in the same request) → 400.
  - `ai_processing: false` also writes `camera: false` and `voice: false` for any currently granted.
  - Writes one row per kind whose effective value or version changes; returns the GET payload.
- `MeView` / `MeSerializer` gain `consent: {required_ok, camera, voice, version}` (`camera`/`voice` false for non-patients).
- Both operations and the `MeSerializer` change go through `ALLOWED_OPERATIONS` and `make api-schema`.

`HasAIConsent` DRF permission (`consent/permissions.py`): for a patient caller, `has(user, "ai_processing")`; others pass. On failure, 403 `{"detail": "consent_required", "missing": [...]}`. Applied to `DocumentListCreateView.post`, `WellnessPlanGenerateView`, `WellnessPlanRegenerateDayView`, `RefreshRiskView`.

### Enforcement (FastAPI)

`core/consent.py`:
- `consent_granted(user_id, kind) -> bool`: literal SQL on `consent_consentrecord`, latest row by `created_at, id`; for `ai_processing` and `professional_terms` also requires `version = CURRENT_VERSION` (constant mirrored from Django; a contract test asserts they are equal).
- `require_consent(*extra: str)` → a FastAPI dependency. With the request's claims and (when present) the target `patient_id`:
  - caller role `patient`: needs own `ai_processing` plus each of `extra`;
  - caller role `doctor` or `caregiver`: needs own `professional_terms`; when the route targets a patient, that patient's `ai_processing`;
  - `extra` kinds (`camera`, `voice`) are checked on the target patient (or the patient caller);
  - failure: `HTTPException(403, {"detail": "consent_required", "missing": [...]})`.
- System callers check only the processed patient's `ai_processing`: internal routes (`X-Internal-Key`, no user) through `require_patient_consent(patient_id)`, and Django's 5-minute `role: "service"` token (document extraction) through the same rule inside `require_consent`.
- Synchronous DB access: follows the event-loop rule (plain `def` or `asyncio.to_thread`).

Where it applies:
- Psychology: `session/start`, `message`, `session/end`, `emotion/frame` (+ `camera`), the emotion websocket (+ `camera`, checked after token verification, close code 4403), `voice/transcribe` (+ `voice`).
- Nutrition `analyse`; screening `tongue/*`, `cataract/*`; clinic POST routes.
- Internal: `monitoring/internal/refresh-tier/{patient_id}`, document extraction, wellness generation, `agent` compose.
- Not gated: GET routes (history, trends, crisis events, sources) and internal maintenance (`knowledge/reindex`).

A static test lists every POST and websocket route in `psychology`, `nutrition`, `screening`, `clinic`, `wellness`, `monitoring`, `extraction`, `agent` routers and fails if one has neither consent dependency nor an entry in `CONSENT_EXEMPT` (with a reason).

Fallbacks that need no new code: coordination compose falls back to templates on a 403; the signup refresh ping logs and continues.

### Frontend

- `missingConsent(me) -> boolean` (pure, tested): true when `me.consent.required_ok` is false.
- `app/[locale]/dashboard/layout.tsx`: when `missingConsent`, redirect to `/[locale]/consent`.
- `app/[locale]/consent/page.tsx`: patient version (what is processed and why, the not-a-diagnosis statement, camera and voice toggles, "I agree"); doctor/caregiver version (AI output is decision support, patient data stays confidential, "I acknowledge"). Shows the version. On success, refetch `/users/me` and go to the dashboard.
- Settings → "Privacy and consent" card: current choices with toggles, "Withdraw AI consent" with an inline confirm (no browser dialogs), history list.
- Hooks in `lib/queries/consent.ts` over `lib/consent-api.ts`; keys include the user id.
- Therapy screen: camera and microphone controls disabled with "Turn on in Settings" when the opt-in is off.
- `components/ai-disclaimer.tsx`: one line, `common.aiDisclaimer` ("AI-generated, for information only. Not a diagnosis. Talk to your care team."), on: therapy chat, meal scanner (replaces `scannerDisclaimer`), wellness plan, risk card, document extraction results, doctor imaging panels, open-cases panel.
- All strings in `messages/en.json`, `fr.json`, `ar.json`.

### Demo data

`generate_synthetic_datasets` writes current-version consent rows for every synthetic user (patients: `ai_processing`, `camera`, `voice`; doctors and caregivers: `professional_terms`).

## Error handling

- FastAPI consent query failure: fail closed (403 `consent_required`), logged without patient data. A consent check must never fail open.
- Django `POST /consent` validation errors: 400 with the offending kinds.
- A withdrawal mid-session: the next AI request gets 403; the frontend treats a 403 `consent_required` from any API like the gate (refetch `/users/me`, which redirects).
- Version bump: required kinds stop passing; users see the consent page on their next navigation.

## Testing

- Django: `state`/`has`/`required_ok` (latest row wins, old version fails, optional kinds ignore version); POST role rules, dependency rule, cascade on withdrawal, no-op rows not written; GET payload and history cap; `HasAIConsent` on the four views; `MeView.consent`; synthetic command writes rows.
- FastAPI: `require_consent` for patient, doctor, caregiver callers, target patient missing consent, camera/voice; internal-route check; websocket close; static route-coverage test; a shared test fixture granting consent so existing route tests keep passing.
- Contract: SQL schema test covers the consent query; `CURRENT_VERSION` equal in both backends.
- Frontend: `missingConsent`, consent hooks (keys, refetch of `/users/me` on success).
- Manual: new patient signup → consent page → AI works; turn camera off → camera button disabled and `emotion/frame` 403; withdraw → back to the consent page, AI routes 403; accept again → works.

## Out of scope

Data deletion and export (D); emails about consent changes (B); a legal privacy policy; age or guardian consent; per-feature consent beyond camera and voice.
