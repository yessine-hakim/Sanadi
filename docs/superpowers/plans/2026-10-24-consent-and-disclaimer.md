# Consent and Medical Disclaimer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Versioned, append-only consent that both backends enforce on every AI path, camera and voice as patient opt-ins, withdrawal in Settings, and one disclaimer line on every AI output.

**Architecture:** A new Django `consent` app owns `ConsentRecord` and the rules (`consent/policy.py`), exposes `GET/POST /api/v1/consent`, adds `consent` to `/users/me`, and refuses patient AI-starting views early. FastAPI reads the same table with literal SQL in `core/consent.py` and every AI-processing route calls `assert_consent` (or `assert_patient_consent` for internal routes). The frontend gates the dashboard on `/users/me`, adds a consent page and a Settings card, and shows `AiDisclaimer` on AI output.

**Tech Stack:** Django 5 + DRF + drf-spectacular, FastAPI + psycopg pool, Next.js 16 + TanStack Query + next-intl, Vitest.

**Spec:** [docs/superpowers/specs/2026-10-24-consent-and-disclaimer-design.md](../specs/2026-10-24-consent-and-disclaimer-design.md)

## Global Constraints

- Branch `feat/consent-disclaimer`. Commit messages carry no AI attribution.
- Never test or migrate against the dev database; summarise test failures, never paste raw pytest output.
- `CURRENT_VERSION = "2026-10-v1"`, identical in Django `consent/policy.py` and FastAPI `core/consent.py` (a contract test checks).
- Kinds: `ai_processing`, `camera`, `voice`, `professional_terms`. Required: patient `ai_processing`; doctor and caregiver `professional_terms`. Optional: patient `camera`, `voice`. Users whose role is none of these are not gated.
- A required kind counts only when its latest row is granted and its version equals `CURRENT_VERSION`; an optional kind counts when its latest row is granted (any version).
- Refusal: Django `403 {"detail": "consent_required", "missing": [...]}`; FastAPI `403 {"detail": {"code": "consent_required", "missing": [...]}}`. The frontend detects the substring `consent_required`.
- FastAPI consent checks fail closed (pool missing or query error → refused), log without patient data, and run off the event loop (`asyncio.to_thread` in `async def` routes).
- FastAPI SQL is literal; `DYNAMIC_SQL` stays empty.
- Disclaimer copy (exact): "AI-generated, for information only. Not a diagnosis. Talk to your care team."
- New frontend data goes through `frontend/lib/queries/` hooks with the user id in every key; no browser dialogs.

## Review Focus

- `POST /consent` with `{"ai_processing": false, "camera": true}` must be 400, not a camera grant without AI consent. Test in Task 2.
- After a version bump, an old-version `ai_processing` row must not count while an old-version `camera` row still does. Test in Task 1.
- A linked doctor with valid terms calling an AI route for a patient who withdrew must get 403. Test in Task 3.
- The consent query failing (no pool, DB error) must refuse, not allow. Test in Task 3.
- The emotion websocket must close with code 4403 when the patient has no camera opt-in. Test in Task 4.

## Spec deviations found while planning

- FastAPI checks are explicit calls (`assert_consent(...)`) inside each route, next to the existing `assert_patient_access(...)`, not a FastAPI dependency: most routes take `patient_id` from the body, which a dependency cannot read before validation. The static coverage test inspects route source for the call.
- FastAPI's 403 body nests the code under `detail` (FastAPI's `HTTPException` shape); Django's is flat. Both contain `consent_required`.

## File map

| File | Responsibility |
|---|---|
| `backend/django_app/consent/{__init__,apps,models,policy,admin,permissions,api_schemas,views,urls}.py` + migration | record, rules, API, permission |
| `backend/django_app/core/{settings,urls,api_schema}.py` | app, route, allowlist |
| `backend/django_app/documents/{views,api_schemas}.py` | `MeView.consent`; `HasAIConsent` on upload |
| `backend/django_app/nutrition/views.py`, `monitoring/views.py` | `HasAIConsent` on generate, regenerate, refresh risk |
| `backend/django_app/clinical/management/commands/generate_synthetic_datasets.py` | demo consent rows |
| `backend/fastapi_ai/core/consent.py` | `consent_granted`, `assert_consent`, `assert_patient_consent` |
| `backend/fastapi_ai/{psychology,nutrition,screening,clinic,wellness,monitoring,extraction,agent}/router.py` | calls |
| `backend/fastapi_ai/tests/conftest.py` | autouse fixture granting consent |
| `backend/contract_tests/test_consent_version.py` | version parity |
| `frontend/lib/{auth,consent-api,consent}.ts`, `lib/queries/{keys,consent,client}.ts` | data, gate helper, refusal event |
| `frontend/components/auth/auth-guard.tsx`, `components/auth-context.tsx` | gate, refetch on refusal |
| `frontend/app/[locale]/consent/page.tsx` | consent page |
| `frontend/components/settings/privacy-consent-card.tsx`, `app/[locale]/dashboard/settings/page.tsx` | Settings card |
| `frontend/components/ai-disclaimer.tsx` + placements | disclaimer |
| `frontend/components/psychology/{session-chat-view,session-voice-view}.tsx` | camera/voice controls |

---

### Task 1: Consent record and rules (Django)

**Files:**
- Create: `backend/django_app/consent/{__init__,apps,models,policy,admin}.py`, `consent/migrations/0001_initial.py` (via `makemigrations consent`), `consent/tests/{__init__,test_policy}.py`
- Modify: `backend/django_app/core/settings.py` (`INSTALLED_APPS` += `"consent"`)

**Interfaces:**
- Produces:
  - `ConsentRecord(user FK CASCADE related_name="consent_records", kind CharField(max_length=32, choices=Kind.choices), version CharField(max_length=32), granted BooleanField, created_at DateTimeField(auto_now_add=True))`, `Meta.indexes = [Index(fields=["user", "kind", "created_at"])]`, `ordering = ["-created_at", "-id"]`. `ConsentRecord.Kind`: `AI_PROCESSING="ai_processing"`, `CAMERA="camera"`, `VOICE="voice"`, `PROFESSIONAL_TERMS="professional_terms"`.
  - `policy.CURRENT_VERSION`, `policy.REQUIRED: dict[str, tuple[str, ...]]`, `policy.OPTIONAL: dict[str, tuple[str, ...]]` (values per Global Constraints).
  - `policy.allowed_kinds(role: str | None) -> tuple[str, ...]` (required + optional for the role).
  - `policy.latest(user_id: int, kind: str) -> ConsentRecord | None`.
  - `policy.has(user_id: int, kind: str) -> bool`.
  - `policy.missing_required(user) -> list[str]`; `policy.required_ok(user) -> bool`.
  - `policy.ConsentError(Exception)` with attribute `kinds: list[str]`.
  - `policy.apply_grants(user, grants: dict[str, bool]) -> None`: validates (kinds outside `allowed_kinds` → `ConsentError`; `camera`/`voice` true while `ai_processing` is neither currently `has` nor granted in `grants` → `ConsentError`); `ai_processing: False` forces `camera`/`voice` to `False`; writes one row (version `CURRENT_VERSION`) per kind whose latest row's `(granted, version)` differs from `(value, CURRENT_VERSION)`; all inside `transaction.atomic()`.
  - Admin: `ConsentRecordAdmin` read-only (`has_add/change/delete_permission` → False), `list_display = ("user", "kind", "granted", "version", "created_at")`, `list_filter = ("kind", "granted", "version")`.

- [ ] **Step 1: Write the failing tests** (`test_policy.py`, factories from `coordination/tests/factories.py`)

| Test | Assertion |
|---|---|
| `test_latest_row_wins` | grant then withdraw `ai_processing` → `has(...) is False` |
| `test_old_version_required_kind_fails_optional_passes` | rows with `version="2025-01-v0"` granted for `ai_processing` and `camera` → `has(ai) is False`, `has(camera) is True` |
| `test_required_ok_per_role` | patient needs `ai_processing`; doctor/caregiver need `professional_terms`; a user with `role=""` → `True` |
| `test_apply_grants_writes_only_changes` | grant `{ai: True, camera: True}` twice → 2 rows total |
| `test_withdraw_ai_cascades` | after granting all three, `apply_grants({ai: False})` → latest `camera`, `voice` rows `granted=False` |
| `test_camera_without_ai_rejected` | `apply_grants({camera: True})` with no AI consent → `ConsentError`, `kinds == ["camera"]`; `{ai: False, camera: True}` → `ConsentError` |
| `test_role_kind_rejected` | patient `{professional_terms: True}` → `ConsentError`; doctor `{camera: True}` → `ConsentError` |
| `test_version_bump_rewrites` | old-version granted `ai` + `apply_grants({ai: True})` → new row with `CURRENT_VERSION` |

- [ ] **Step 2: Run** — `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test consent` → FAIL (no app).
- [ ] **Step 3: Implement the app, `makemigrations consent`.**
- [ ] **Step 4: Run** — `manage.py test consent` → PASS; `makemigrations --check --dry-run` → no changes; ruff clean.
- [ ] **Step 5: Commit** — `feat(consent): append-only consent record and rules`

---

### Task 2: Consent API, `/users/me`, early refusals, demo rows (Django)

**Files:**
- Create: `backend/django_app/consent/{api_schemas,views,urls,permissions}.py`, `consent/tests/{test_api,test_permissions}.py`
- Modify: `backend/django_app/core/urls.py` (`path("api/v1/", include("consent.urls"))`), `core/api_schema.py` (`ALLOWED_OPERATIONS` += `("GET", "/api/v1/consent")`, `("POST", "/api/v1/consent")`), `documents/views.py` (`MeView.get`, `DocumentListCreateView`), `documents/api_schemas.py` (`MeSerializer`), `nutrition/views.py` (`WellnessPlanGenerateView`, `WellnessPlanRegenerateDayView`), `monitoring/views.py` (`RefreshRiskView`), `clinical/management/commands/generate_synthetic_datasets.py`; regenerated `frontend/lib/api/schema/django.json`, `frontend/lib/api/django.d.ts`

**Interfaces:**
- Consumes: Task 1 `policy`.
- Produces:
  - `GET /api/v1/consent` → `ConsentStateSerializer`: `version: str`, `required_ok: bool`, `kinds: dict[str, {granted: bool, version: str, at: datetime} | None]` (only the role's `allowed_kinds`), `history: list[{kind, granted, version, at}]` (newest first, at most 20).
  - `POST /api/v1/consent` body `ConsentUpdateSerializer` `{grants: dict[str, bool]}` → 200 with the GET payload; `ConsentError` → 400 `{"detail": "invalid_consent", "kinds": [...]}`.
  - `consent.permissions.HasAIConsent` (DRF `BasePermission`): safe methods pass; non-patients pass; patient without `has(user.pk, "ai_processing")` → raises `PermissionDenied` whose response body is `{"detail": "consent_required", "missing": ["ai_processing"]}` (use a custom `APIException` subclass with `status_code = 403` and that `default_detail` dict).
  - `MeSerializer.consent = ConsentSummarySerializer()` with `required_ok: bool`, `camera: bool`, `voice: bool`, `version: str` (`camera`/`voice` false for non-patients).
  - `consent/testing.py`: `grant_all(user) -> None` (grants every kind in `allowed_kinds(user.role)` at `CURRENT_VERSION`). Existing tests that POST to the four gated views as a patient (documents upload, wellness generate/regenerate, refresh risk) call it in `setUp` so they keep passing; find them with `grep -rln "DocumentListCreateView\|wellness-plan/generate\|regenerate-day\|refresh-risk\|RefreshRiskView" backend/django_app --include=test_*.py`.

- [ ] **Step 1: Write the failing tests**

| Test | Assertion |
|---|---|
| `test_get_lists_role_kinds_and_history` | patient sees keys `ai_processing, camera, voice`; doctor sees `professional_terms` only; `history` capped at 20 |
| `test_post_grants_and_returns_state` | patient POST `{ai: true, camera: true}` → 200, `required_ok` true, `kinds.camera.granted` true |
| `test_post_camera_with_ai_false_is_400` | `{ai_processing: false, camera: true}` → 400, `kinds == ["camera"]` |
| `test_post_wrong_kind_for_role_is_400` | doctor `{camera: true}` → 400 |
| `test_me_has_consent_summary` | patient with no rows → `consent == {"required_ok": False, "camera": False, "voice": False, "version": "2026-10-v1"}`; superuser with no role → `required_ok` True |
| `test_has_ai_consent_refuses_patient_views` | for `DocumentListCreateView` POST, `WellnessPlanGenerateView`, `WellnessPlanRegenerateDayView`, `RefreshRiskView`: patient without consent → 403 with `detail == "consent_required"`; `DocumentListCreateView` GET → 200 |
| `test_has_ai_consent_lets_doctor_through` | permission `has_permission` is True for a doctor request |
| `test_synthetic_command_grants_consent` | after `call_command("generate_synthetic_datasets")`, every synthetic user `required_ok` True and patients have `camera`, `voice` |

- [ ] **Step 2: Run** — `manage.py test consent documents nutrition monitoring clinical` → new tests FAIL.
- [ ] **Step 3: Implement**; add `HasAIConsent` to each view's `permission_classes` (keep `IsAuthenticated` first). In the synthetic command, call `policy.apply_grants` for each synthetic user after it is created.
- [ ] **Step 4: Run** — same labels → PASS; `manage.py test` (full) → OK; ruff clean; then `make api-schema` (repo root) and `cd frontend && pnpm exec tsc --noEmit` → clean.
- [ ] **Step 5: Commit** — `feat(consent): consent API, /users/me summary, early refusals`

---

### Task 3: FastAPI consent checks

**Files:**
- Create: `backend/fastapi_ai/core/consent.py`, `backend/fastapi_ai/tests/test_consent.py`, `backend/contract_tests/test_consent_version.py`
- Modify: `backend/fastapi_ai/tests/conftest.py` (autouse fixture + `real_consent` marker)

**Interfaces:**
- Produces:
  - `CURRENT_VERSION = "2026-10-v1"`; `REQUIRED_KINDS = frozenset({"ai_processing", "professional_terms"})`.
  - `consent_granted(user_id: int, kind: str) -> bool`: one literal query on `consent_consentrecord` (`WHERE user_id = %s AND kind = %s ORDER BY created_at DESC, id DESC LIMIT 1`, selecting `granted, version`); required kinds also need `version == CURRENT_VERSION`; `get_connection_pool()` None or any exception → `False` (log kind and exception type only).
  - `assert_consent(claims: dict, patient_id: int | None = None, extra: tuple[str, ...] = ()) -> None`:
    - role `patient`: target = `patient_id or claim_user_id(claims)`; needs target `ai_processing` + each `extra` on target.
    - role `doctor`/`caregiver`: needs own `professional_terms`; if `patient_id`: that patient's `ai_processing` + each `extra`.
    - role `service`: target = `patient_id or claim_user_id(claims)`; `ai_processing` + `extra`.
    - Missing list entries are the kind names; any missing → `HTTPException(403, detail={"code": "consent_required", "missing": missing})`.
  - `assert_patient_consent(patient_id: int) -> None`: `ai_processing` on the patient, same 403.
  - conftest: an autouse fixture monkeypatching `core.consent.consent_granted` to `lambda user_id, kind: True` unless the test has `@pytest.mark.real_consent`; register the marker in `pytest_configure`.
  - Contract test: `assert consent.policy.CURRENT_VERSION == core.consent.CURRENT_VERSION` (import both as `test_task_names.py` does).

- [ ] **Step 1: Write the failing tests** (`test_consent.py`, all `@pytest.mark.real_consent`, monkeypatching the query layer with a dict of `(user_id, kind) -> (granted, version)`)

| Test | Assertion |
|---|---|
| `test_patient_needs_own_ai_consent` | patient 7 without row → 403 `missing == ["ai_processing"]`; with current row → passes |
| `test_old_version_required_fails` | patient 7 `ai_processing` granted at `"2025-01-v0"` → 403 |
| `test_camera_extra` | patient with AI but no camera, `extra=("camera",)` → 403 `["camera"]` |
| `test_doctor_needs_terms_and_patient_consent` | doctor with terms, patient 7 withdrawn → 403 `["ai_processing"]`; doctor without terms, no patient → 403 `["professional_terms"]` |
| `test_service_uses_token_user_as_patient` | `{"role": "service", "user_id": 7}` with no row → 403 |
| `test_patient_consent_internal` | `assert_patient_consent(7)` refused / allowed |
| `test_fails_closed` | `get_connection_pool` returns None → `consent_granted(...) is False`; cursor raising → `False` |

- [ ] **Step 2: Run** — `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q tests/test_consent.py` → FAIL.
- [ ] **Step 3: Implement `core/consent.py`, the conftest fixture, the contract test.**
- [ ] **Step 4: Run** — FastAPI full suite → pass; `make contract` (repo root) → pass (SQL schema test sees the new query after Task 1's migration).
- [ ] **Step 5: Commit** — `feat(consent): FastAPI consent checks, fail closed`

---

### Task 4: Wire the checks into every AI route

**Files:**
- Modify: `backend/fastapi_ai/{psychology,nutrition,screening,clinic,wellness,monitoring,extraction,agent}/router.py`
- Create: `backend/fastapi_ai/tests/test_consent_coverage.py`

**Interfaces:**
- Consumes: Task 3 `assert_consent`, `assert_patient_consent`.

Calls (after the existing `assert_patient_access`, where there is one; wrap in `await asyncio.to_thread(...)` inside `async def` routes):

| Route | Call |
|---|---|
| psychology `session/start`, `message`, `session/end` | `assert_consent(claims, payload.patient_id)` (if `MessageRequest` has no `patient_id`, use the session's patient as the existing code resolves it) |
| psychology `emotion/frame` | `assert_consent(claims, payload.patient_id, ("camera",))` |
| psychology `ws/emotion/{patient_id}` | after token verification and access: `assert_consent(claims, patient_id, ("camera",))`; on `HTTPException` close with code `4403` |
| psychology `voice/transcribe` | `assert_consent(claims, None, ("voice",))` |
| nutrition `analyse`; screening `tongue/infer`, `tongue/gradcam`, `cataract/infer`, `cataract/gradcam`; extraction route | `assert_consent(claims)` |
| clinic `priority-review` | `assert_consent(claims, payload.patient_id)` |
| clinic dfu, thermal, retinopathy infer and gradcam/xai (6 routes) | `assert_consent(claims, patient_id)` |
| wellness `weekly-plan/generate` | `assert_patient_consent(req.patient_id)` |
| monitoring `internal/refresh-tier/{patient_id}` | `assert_patient_consent(patient_id)` |
| agent compose | `assert_patient_consent(req.patient_id)` |

`CONSENT_EXEMPT = {"/psychology/knowledge/reindex": "internal maintenance, no patient data"}` in the coverage test.

- [ ] **Step 1: Write the failing tests**
  - `test_consent_coverage.py`: walk `main.app.routes`; for every `APIRoute` with `POST` and every `APIWebSocketRoute` whose path starts with one of `/psychology`, `/nutrition`, `/screening`, `/clinic`, `/wellness`, `/monitoring`, `/extraction`, `/agent` (use the actual mounted prefixes), assert `"assert_consent(" in src or "assert_patient_consent(" in src` (`src = inspect.getsource(route.endpoint)`) or the path is in `CONSENT_EXEMPT`.
  - `@pytest.mark.real_consent` route tests with `TestClient` and `dependency_overrides[get_current_claims]` (as `test_image_upload_size_limit.py`): `voice/transcribe` as a patient without `voice` → 403 body contains `consent_required`; the emotion websocket without `camera` closes with `4403` (the websocket verifies its token itself, so monkeypatch `psychology.router`'s token decode and `assert_patient_access` rather than overriding `get_current_claims`); `internal/refresh-tier/7` with the internal key and no consent → 403.
- [ ] **Step 2: Run** — `pytest -q tests/test_consent_coverage.py tests/test_consent.py` → FAIL.
- [ ] **Step 3: Add the calls.**
- [ ] **Step 4: Run** — FastAPI full suite → pass (the autouse fixture keeps existing route tests green); `test_event_loop.py` still passes.
- [ ] **Step 5: Commit** — `feat(consent): every AI route checks consent`

---

### Task 5: Frontend gate and consent page

**Files:**
- Create: `frontend/lib/consent-api.ts`, `frontend/lib/consent.ts`, `frontend/lib/consent.test.ts`, `frontend/lib/queries/consent.ts`, `frontend/lib/queries/consent.test.ts`, `frontend/app/[locale]/consent/page.tsx`
- Modify: `frontend/lib/auth.ts` (`AuthUser.consent` + mapping in every `/users/me` mapper), `frontend/lib/queries/keys.ts`, `frontend/lib/queries/client.ts`, `frontend/components/auth/auth-guard.tsx`, `frontend/components/auth-context.tsx`, `frontend/messages/{en,fr,ar}.json`

**Interfaces:**
- Consumes: Task 2 generated types (use the names in `frontend/lib/api/django.d.ts`).
- Produces:
  - `AuthUser.consent: { required_ok: boolean; camera: boolean; voice: boolean; version: string } | null`.
  - `missingConsent(user: AuthUser | null): boolean` — true only when `user?.consent` exists and `required_ok` is false.
  - `isConsentRefusal(error: unknown): boolean` — true when `String((error as Error)?.message ?? error)` contains `consent_required`.
  - `CONSENT_REFUSED_EVENT = 'sanadi:consent-required'`; `client.ts` `QueryCache` and `MutationCache` `onError` dispatch it on `window` when `isConsentRefusal`.
  - `consentKeys.state(userId: string)`; `useConsent(userId)`; `updateConsentOptions(client: QueryClient, userId: string, onChanged: () => Promise<void> | void)` — `mutationFn: (grants: Record<string, boolean>) => postConsent(grants)`, `onSuccess` sets the state cache and awaits `onChanged`.
  - `AuthGuard`: after loading, if `missingConsent(user)` → `router.replace(\`/${locale}/consent\`)` and render nothing. `AuthProvider` listens for `CONSENT_REFUSED_EVENT` and calls `refreshUser()`.
  - Consent page: uses `useAuth()` (not `AuthGuard`); patient form = intro, bullet points, camera and voice checkboxes, "I agree" → `{ai_processing: true, camera, voice}`; doctor/caregiver form = bullet points, "I acknowledge" → `{professional_terms: true}`; shows the version; on success `refreshUser()` then `router.replace(\`/${locale}/dashboard\`)`; errors shown inline.
- Copy (`consent` namespace, translate fr and ar with identical keys):
  - `patientTitle` "Your consent to AI processing"; `patientIntro` "Sanadi uses AI to analyse the health data you share: your profile and glucose readings, the medical documents you upload, meal photos, and your messages in therapy sessions. The results help you and your care team. They are not a diagnosis."
  - `patientPoint1` "Your data is stored by Sanadi and shared only with the doctors and caregivers you link."; `patientPoint2` "AI services process your data only to produce results for you."; `patientPoint3` "You can withdraw consent at any time in Settings. AI features then stop."
  - `cameraLabel` "Allow camera-based emotion detection in therapy sessions"; `voiceLabel` "Allow voice recording and transcription in therapy sessions"; `agree` "I agree"
  - `proTitle` "Professional terms"; `proPoint1` "AI output in Sanadi is decision support, not a diagnosis. Clinical judgement stays with you."; `proPoint2` "Patient data you see is confidential and may be used only for their care."; `proPoint3` "Your access to patient data is recorded in the audit log."; `acknowledge` "I acknowledge"
  - `version` "Version {version}"

- [ ] **Step 1: Write the failing tests** — `consent.test.ts`: `missingConsent` (null user, no consent field, `required_ok` true/false); `isConsentRefusal` (an `Error` whose message is a JSON body containing `consent_required` → true; other errors → false). `queries/consent.test.ts`: keys include the user id; `updateConsentOptions(...).onSuccess` writes the cache and calls `onChanged`; a query error containing `consent_required` dispatches `CONSENT_REFUSED_EVENT` (spy on `window.dispatchEvent`, `vi.stubGlobal('window', ...)` if the node environment lacks it).
- [ ] **Step 2: Run** — `cd frontend && pnpm test -- lib/consent lib/queries/consent` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — `pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build` → pass.
- [ ] **Step 5: Commit** — `feat(consent): dashboard gate and consent page`

---

### Task 6: Settings card, therapy controls, disclaimer

**Files:**
- Create: `frontend/components/settings/privacy-consent-card.tsx`, `frontend/components/ai-disclaimer.tsx`
- Modify: `frontend/app/[locale]/dashboard/settings/page.tsx`, `frontend/components/psychology/{session-chat-view,session-voice-view}.tsx` (and `app/[locale]/dashboard/psychology/page.tsx` if the voice-mode entry lives there), disclaimer placements: therapy chat view, `app/[locale]/dashboard/nutrition/page.tsx` (replace `scannerDisclaimer` usage; delete the key from all three message files), the wellness plan screen, `components/monitoring/risk-stratification-card.tsx`, the document extraction result view, `components/clinical/{dfu-segmentation-panel,retinopathy-panel,thermal-foot-panel,open-cases-panel}.tsx`; `frontend/messages/{en,fr,ar}.json`

**Interfaces:**
- Consumes: Task 5 hooks, `useAuth().user.consent`.
- Produces: `PrivacyConsentCard()` (no props; reads `useAuth()`); `AiDisclaimer({ className }: { className?: string })` rendering `t('common.aiDisclaimer')` as a small muted line with an info icon.
- Settings card: toggles for the role's kinds (patients: camera, voice; their changes POST immediately), "Withdraw AI consent" (patients) / "Withdraw acknowledgement" (doctors, caregivers) → inline confirm row → POST `{ai_processing: false}` / `{professional_terms: false}` → `refreshUser()` (the gate then redirects); history list (kind, Granted/Withdrawn, version, date).
- Therapy: camera toggle disabled when `!user.consent?.camera`, voice-mode entry and dictation mic disabled when `!user.consent?.voice`, each with `t('psychology.enableInSettings')` "Turn on in Settings" as the button title and visible hint.
- Copy: `common.aiDisclaimer` (Global Constraints); `settings.privacyTitle` "Privacy and consent", `settings.withdrawAi` "Withdraw AI consent", `settings.withdrawTerms` "Withdraw acknowledgement", `settings.withdrawConfirm` "AI features stop until you consent again.", `settings.confirm` "Withdraw", `settings.cancel` "Cancel", `settings.consentHistory` "Consent history", `settings.granted` "Granted", `settings.withdrawn` "Withdrawn"; translate fr and ar.

- [ ] **Step 1: Write a failing test** for any new pure logic (e.g. a `historyLabel(row)` helper if you add one); components are checked in the manual pass (no component harness).
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run** — `pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build` → pass; `grep -r scannerDisclaimer frontend/app frontend/components frontend/messages` → nothing.
- [ ] **Step 4: Commit** — `feat(consent): privacy settings, therapy opt-in controls, AI disclaimer`

---

### Task 7: Docs and checks

**Files:**
- Modify: `AGENTS.md` (Architecture rules: one bullet on consent — the record, the two check helpers, fail closed, the coverage test, `CURRENT_VERSION` parity; gap-fix line: C implemented with spec and plan links), `backend/ARCHITECTURE.md` if it lists cross-cutting rules (one short paragraph), the spec's Status line.

- [ ] **Step 1: Update docs.**
- [ ] **Step 2: Full checks** — Django `manage.py test`; FastAPI `pytest -q`; `make contract`; ruff; frontend lint/test/tsc/build. All pass.
- [ ] **Step 3: Manual loop** (if the stack runs: `make db-up`, `make backend-local`, `pnpm dev`): new patient signup → consent page → agree with camera off → therapy camera button disabled, `emotion/frame` 403; Settings → withdraw → redirected to consent page; AI route 403; agree again → works; a doctor's first login shows the terms page.
- [ ] **Step 4: Commit** — `docs: consent and disclaimer`
