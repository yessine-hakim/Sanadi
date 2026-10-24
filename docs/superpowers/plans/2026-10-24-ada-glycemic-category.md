# ADA Glycemic Category Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the LightGBM "diabetes probability" headline with a deterministic ADA 2026 category card, add a separate AI screening card for the image models, and keep the Low/High/Critical urgency tier working for alerts and dashboards.

**Architecture:** Django owns the rules (it owns the profile, lab results, glucose log and `labs.canonicalize`). A pure classifier in `monitoring/glycemic.py` decides the category from a list of counted tests; `monitoring/glycemic_service.py` gathers the tests, caches the result in a new `GlycemicStatus` row, and pokes FastAPI's existing refresh-tier route. FastAPI stops running the tabular model: it reads the `GlycemicStatus` row with literal SQL, derives the tier from the category plus the existing image overrides, and persists `RiskAssessment` as today. The risk-stratification API returns an `ada` block (computed live) and an `ai` block; the frontend renders two cards.

**Tech Stack:** Django 5 + DRF, FastAPI + psycopg (literal SQL), PostgreSQL (pgvector image), Next.js 16 + React 19 + next-intl, Vitest.

**Spec:** [docs/superpowers/specs/2026-10-24-ada-glycemic-category-design.md](../specs/2026-10-24-ada-glycemic-category-design.md)

## Global Constraints

- ADA *Standards of Care in Diabetes—2026*, Section 2 (Diabetes Care 49 Suppl 1:S27-S49). Bands: HbA1c prediabetes 5.7 to 6.4 %, diabetes at or above 6.5 %; FPG prediabetes 100 to 125 mg/dL, diabetes at or above 126; 2hPG prediabetes 140 to 199, diabetes at or above 200; random glucose is never used.
- Categories (stable string values): `insufficient`, `normal`, `prediabetes`, `diabetes_unconfirmed`, `diabetes_confirmed`, `known_diabetes`.
- Tier mapping: `insufficient`, `normal`, `prediabetes` give `low`; `diabetes_unconfirmed`, `diabetes_confirmed`, `known_diabetes` give `high`. `critical` only from the existing image overrides (proliferative or severe DR with confidence at or above 0.75, DFU score at or above 0.50, severe cataract with confidence at or above 0.75). Moderate DR or moderate cataract (confidence at or above 0.75) lifts `low` to `high`.
- Window: a test counts for 365 days. Dedupe by (kind, date).
- "Diabetes (confirmed)" needs two lab-sourced results in the diabetes band (same test on two dates, or two different tests). Self-entered profile values never confirm. A profile value is ignored only when a lab-sourced result of the same kind in the window is dated on or after the profile value's date; a newer profile value still counts (it never confirms).
- Glucose context counts only as `fasting` (FPG) or `two_hour_ogtt` (2hPG). `random` and `unknown` never classify. Home meter and CGM readings (`GlucoseReading`) never classify; they only drive a nudge when the median of fasting readings in the last 14 days is at least 126.
- No percentage or "probability of diabetes" anywhere in the patient-facing risk response or UI.
- Repo rules (AGENTS.md): work on a branch (`ada-glycemic-category`), conventional commits, no AI attribution in commits or PRs. Patient scope goes through `_resolve_patient_scope` (the access chokepoint). FastAPI SQL is literal and must pass `backend/contract_tests/test_sql_schema_contract.py`. Run migrations and tests only against throwaway databases (`manage.py test`, `make contract`); never migrate the dev database. Windows: run `make` from Git Bash; Docker Desktop must be up.
- Commands: Django tests `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test --noinput <label>`; FastAPI `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q <path>`; contract `make contract`; schema `make api-schema`; frontend `cd frontend && pnpm test && pnpm exec tsc --noEmit && pnpm lint`.

## Review Focus

1. A patient types the HbA1c from a report and also uploads that report: must not read as "confirmed" (Task 2 test).
2. Glucose with context `unknown` or `random` never produces prediabetes or diabetes (Task 2 test).
3. A result exactly 365 days old counts, 366 does not; one in and one out of the window cannot confirm (Task 2 test).
4. `diabetes_diagnosed=true` with normal values shows `known_diabetes` and tier `high`, never "needs confirmation" (Task 2 and Task 5 tests).
5. A doctor or caregiver requesting another patient's card gets that patient's status only through the access chokepoint, and a patient with no data gets `insufficient` with a prompt, not an error (Task 5 test).

---

## File structure

| File | Responsibility |
|---|---|
| `backend/django_app/users/models.py` + new migration | Three new `PatientProfile` fields |
| `backend/django_app/monitoring/glycemic.py` (new) | Pure rules: `Test`, `classify`, tier mapping, no DB |
| `backend/django_app/monitoring/glycemic_inputs.py` (new) | Gather counted tests from profile and labs; meter nudge; screening line facts |
| `backend/django_app/monitoring/glycemic_service.py` (new) | `current_status`, `refresh_glycemic_status`, upsert `GlycemicStatus` |
| `backend/django_app/monitoring/risk_refresh.py` (new) | `trigger_fusion_refresh(patient_id)` moved out of `core/auth_views.py` |
| `backend/django_app/monitoring/models.py` + new migration | `GlycemicStatus` model |
| `backend/django_app/monitoring/views.py` | `MonitoringRiskStratificationView` response |
| `backend/fastapi_ai/monitoring/services/tier.py` (new) | `derive_tier`: category plus image overrides |
| `backend/fastapi_ai/monitoring/services/fusion_service.py`, `persistence.py`, `alert_generator.py` | Drop tabular model; read the status row; persist; alert prompt |
| `frontend/lib/ada-category.ts` (new), `frontend/components/monitoring/ada-category-card.tsx`, `ai-screening-card.tsx` (new), `risk-stratification-card.tsx` (deleted) | Two cards and their view-model |

---

### Task 1: Profile fields and glucose context

**Files:**
- Modify: `backend/django_app/users/models.py` (`PatientProfile`), `backend/django_app/core/auth_views.py` (`_PATIENT_PROFILE_FIELDS`, `_PatientProfileSerializer`), `backend/django_app/documents/views.py` (`MeView.get` payload and `patch` `profile_updatable`)
- Create: `backend/django_app/users/migrations/0009_glycemic_profile_fields.py`
- Test: `backend/django_app/users/tests/test_glycemic_profile.py` (create the package files if `users/tests` is absent)

**Interfaces:**
- Produces: `PatientProfile.blood_glucose_context: CharField(max_length=16, choices=GlucoseContext.choices, default="unknown")` with `GlucoseContext` values `fasting`, `two_hour_ogtt`, `random`, `unknown`; `PatientProfile.diabetes_diagnosed: BooleanField(default=False)`; `PatientProfile.glycemic_values_updated_at: DateTimeField(null=True, blank=True)`, set to `timezone.now()` by `MeView.patch` and by signup whenever `hba1c_level`, `blood_glucose_level` or `blood_glucose_context` is part of the saved changes. All three are returned by `GET /api/v1/users/me` and accepted by `PATCH` and by registration.

- [ ] **Step 1: Write the failing tests**: `test_patch_sets_context_and_timestamp` (PATCH `blood_glucose_level=138, blood_glucose_context="fasting"` stores both and a non-null `glycemic_values_updated_at`), `test_patch_diagnosed_flag_round_trips` (PATCH then GET returns `diabetes_diagnosed: true`), `test_invalid_context_is_rejected` (400), `test_register_accepts_new_fields`, `test_unrelated_patch_leaves_timestamp_unchanged`.
- [ ] **Step 2: Run to verify they fail**: `manage.py test --noinput users.tests.test_glycemic_profile`, expect FAIL (fields unknown).
- [ ] **Step 3: Implement** the model fields, the migration (via `makemigrations`; check the generated name is `0009_*`), the choices validation in `MeView.patch` (reject a context outside the four values with 400, same error style as the surrounding code), the timestamp rule, the `GET` payload and registration fields.
- [ ] **Step 4: Run the new tests and `manage.py test --noinput users core documents`**, expect PASS.
- [ ] **Step 5: Commit** `feat(users): glucose context, diagnosed flag and values timestamp on the patient profile`.

### Task 2: The rules (pure classifier)

**Files:**
- Create: `backend/django_app/monitoring/glycemic.py`
- Test: `backend/django_app/monitoring/tests/test_glycemic.py`

**Interfaces:**
- Produces:
  - `class Kind(StrEnum): HBA1C, FPG, OGTT2H` and `class Source(StrEnum): PROFILE, LAB`
  - `@dataclass(frozen=True) class Test: kind: Kind; value: float; on: date; source: Source`
  - `class Category(StrEnum)` with the six values from Global Constraints
  - `def band(test: Test) -> Literal["normal", "prediabetes", "diabetes"]`
  - `@dataclass(frozen=True) class Result: category: Category; tier: Literal["low","high"]; counted: tuple[Test, ...]; discordant: bool; ignored_profile: tuple[Test, ...]`
  - `def classify(tests: Sequence[Test], *, diagnosed: bool, today: date) -> Result`
  - `WINDOW_DAYS = 365`

- [ ] **Step 1: Write the failing tests** (parametrised, assertions exact):
  - Boundaries (`band`): HbA1c 5.6 normal, 5.7 prediabetes, 6.4 prediabetes, 6.5 diabetes; FPG 99 normal, 100 prediabetes, 125 prediabetes, 126 diabetes; OGTT2H 139 normal, 140 prediabetes, 199 prediabetes, 200 diabetes.
  - `test_categories`: no tests gives `insufficient`; lab HbA1c 5.4 gives `normal`; lab HbA1c 6.0 gives `prediabetes`; lab HbA1c 6.6 alone gives `diabetes_unconfirmed` with `discordant=False`; lab HbA1c 6.6 plus lab FPG 130 gives `diabetes_confirmed`; lab HbA1c 6.6 on two dates 30 days apart gives `diabetes_confirmed`; lab HbA1c 6.6 plus lab FPG 95 gives `diabetes_unconfirmed` with `discordant=True`; lab FPG 138 plus profile HbA1c 5.5 gives `diabetes_unconfirmed` and `discordant=True`.
  - `test_profile_never_confirms`: profile HbA1c 6.6 plus profile FPG 130 gives `diabetes_unconfirmed`.
  - `test_profile_value_ignored_when_lab_of_same_kind_exists` (Review Focus 1): profile HbA1c 6.6 plus lab HbA1c 6.6 gives `diabetes_unconfirmed` and the profile test appears in `ignored_profile`.
  - `test_window_edges` (Review Focus 3): a result `today - 365 days` counts; `today - 366 days` does not (`insufficient`); lab HbA1c 6.6 inside plus lab FPG 130 outside gives `diabetes_unconfirmed`.
  - `test_diagnosed_overrides` (Review Focus 4): `diagnosed=True` with lab HbA1c 5.4 gives `known_diabetes`, tier `high`.
  - `test_same_kind_same_date_counts_once`.
  - `test_tier_mapping`: each category maps per Global Constraints.
- [ ] **Step 2: Run to verify they fail**: `manage.py test --noinput monitoring.tests.test_glycemic`, expect FAIL (module missing).
- [ ] **Step 3: Implement** `glycemic.py` to the signatures above. Order of decisions: diagnosed first; drop tests older than the window; drop profile tests whose kind has a lab test in the window; dedupe by (kind, on); then insufficient, diabetes-band handling (two lab-sourced diabetes-band results gives confirmed, otherwise unconfirmed, `discordant` true when any counted result is below the diabetes band), prediabetes, normal.
- [ ] **Step 4: Run to verify they pass.**
- [ ] **Step 5: Commit** `feat(monitoring): ADA 2026 glycemic classifier with boundary tests`.

### Task 3: Gather tests, meter nudge and screening line facts

**Files:**
- Create: `backend/django_app/monitoring/glycemic_inputs.py`
- Test: `backend/django_app/monitoring/tests/test_glycemic_inputs.py`

**Interfaces:**
- Consumes: `glycemic.Test`, `glycemic.Kind`, `glycemic.Source`; `monitoring.labs.canonicalize(test_name, numeric_value, unit) -> tuple[str, float] | None`; `PatientLabResult`, `GlucoseReading`, `PatientProfile`.
- Produces:
  - `def gather_tests(patient_id: int, today: date) -> tuple[list[Test], bool]` returning the tests and the patient's `diabetes_diagnosed`.
  - `def is_fasting_name(test_name: str) -> bool` (tokens: fasting, fpg, fbg, jeun) and `def is_ogtt_name(test_name: str) -> bool` (tokens: ogtt, hgpo, 75g).
  - `def meter_nudge(patient_id: int, today: date) -> bool`
  - `def screening_line(patient_id: int) -> dict` returning `{"suggested": bool, "reasons": list[str]}` with reasons from `{"age_35_plus", "bmi_25_plus_with_risk_factor"}`; risk factors known: `hypertension`, `heart_disease`.

- [ ] **Step 1: Write the failing tests**: `test_lab_hba1c_in_mmol_mol_is_converted` (HbA1c 48 mmol/mol becomes 6.5), `test_lab_glucose_counts_only_when_name_marks_fasting` ("Glucose a jeun" 130 mg/dL becomes an FPG test, "Glycemie" 130 yields none), `test_ogtt_name_gives_ogtt2h`, `test_profile_hba1c_uses_values_timestamp_date`, `test_profile_glucose_context_unknown_or_random_yields_no_test` (Review Focus 2), `test_profile_glucose_fasting_yields_fpg`, `test_meter_readings_never_become_tests`, `test_meter_nudge_true_when_median_fasting_14d_at_least_126_and_false_otherwise`, `test_screening_line` (age 36 gives `age_35_plus`; age 30 with BMI 27 and hypertension gives `bmi_25_plus_with_risk_factor`; age 30 with BMI 27 and no risk factor gives `suggested=False`).
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** as described. Lab test date is `observed_at or created_at` as a local date; a lab row that `canonicalize` rejects is skipped; the profile glucose test is dated from `glycemic_values_updated_at` (skipped when null).
- [ ] **Step 4: Run to verify they pass.**
- [ ] **Step 5: Commit** `feat(monitoring): gather ADA tests from profile and lab results`.

### Task 4: Status model, refresh hooks, retire the profile sync

**Files:**
- Modify: `backend/django_app/monitoring/models.py`, `backend/django_app/core/auth_views.py` (remove `_trigger_fusion_refresh`, call the new helper), `backend/django_app/monitoring/views.py` (`RefreshRiskView` uses the helper), `backend/django_app/documents/views.py` (`MeView.patch` refresh after glycemic fields change), `backend/django_app/documents/services/pipeline.py:210` (refresh instead of `sync_profile`), `backend/django_app/monitoring/glucose_views.py:61` (drop the `sync_profile` call), `backend/django_app/monitoring/management/commands/seed_demo_glucose.py:118`
- Delete: `backend/django_app/monitoring/sync.py`, `backend/django_app/monitoring/tests/test_sync.py`
- Create: `backend/django_app/monitoring/glycemic_service.py`, `backend/django_app/monitoring/risk_refresh.py`, `backend/django_app/monitoring/migrations/0012_glycemicstatus.py`
- Test: `backend/django_app/monitoring/tests/test_glycemic_service.py`

**Interfaces:**
- Consumes: `glycemic.classify`, `glycemic_inputs.gather_tests`, `meter_nudge`, `screening_line`.
- Produces:
  - `GlycemicStatus(patient: OneToOneField(User, related_name="glycemic_status"), category: CharField(16), tier: CharField(8), evidence: JSONField(default=dict), computed_at: DateTimeField)` (table `monitoring_glycemicstatus`).
  - `def current_status(patient_id: int, today: date | None = None) -> dict` returning `{"category", "tier", "discordant", "counted": [{"kind","value","on","source"}], "ignored_profile": [...], "meter_nudge": bool, "screening": {...}}`.
  - `def refresh_glycemic_status(patient_id: int) -> GlycemicStatus`: upserts the row and then calls `trigger_fusion_refresh`.
  - `def trigger_fusion_refresh(patient_id: int) -> None` in `risk_refresh.py`: the existing best-effort `httpx.post` to `/monitoring/internal/refresh-tier/{id}` moved verbatim, logging failures, never raising.

- [ ] **Step 1: Write the failing tests**: `test_refresh_creates_then_updates_row` (patch `trigger_fusion_refresh`; first call creates `insufficient`, adding a lab HbA1c 6.6 and refreshing updates to `diabetes_unconfirmed`), `test_profile_patch_triggers_refresh_when_glycemic_field_changes_only` (PATCH `hba1c_level` triggers; PATCH `allergies` does not), `test_lab_pipeline_triggers_refresh`, `test_glucose_log_write_does_not_change_status`, `test_refresh_failure_never_raises`. Update `test_dashboard_glucose.py` and `test_glucose_api.py` expectations that relied on the profile sync.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the model and migration (next number after `0011`), the service, the helper move, and the hook calls. Remove `sync.py`, its tests and every caller. `refresh_glycemic_status` must be safe to call inside a request: failures to reach FastAPI are logged only.
- [ ] **Step 4: Run `manage.py test --noinput monitoring users documents core`**, expect PASS.
- [ ] **Step 5: Commit** `feat(monitoring): glycemic status row with refresh hooks, retire profile sync`.

### Task 5: Risk-stratification API (ADA block and AI block)

**Files:**
- Modify: `backend/django_app/monitoring/views.py` (`MonitoringRiskStratificationView`, around line 490)
- Test: `backend/django_app/monitoring/tests/test_risk_stratification.py`

**Interfaces:**
- Consumes: `glycemic_service.current_status`; `RiskAssessment.drivers` (JSON); `ScreeningResult` (latest per modality).
- Produces response shape: `{"ada": {category, tier, discordant, counted, ignored_profile, meter_nudge, screening, next_step_key} | null, "ai": {"signals": [{"modality", "label", "score", "risk_label", "captured_at"}]}, "current": {id, patient_id, patient_username, tier, recommendation, assessed_at, relative_time, reasons, override_reason} | null, "previous": {tier, assessed_at} | null, "trend": "first" | "worsening" | "improving" | "stable"}`. No `score`, `confidence`, `n_models_used` or `delta_score` keys. `trend` compares tier rank. `next_step_key` is one of `add_tests`, `retest_3_years`, `retest_yearly`, `repeat_and_see_clinician`, `see_clinician`, `known_diabetes`.

- [ ] **Step 1: Write the failing tests**: `test_patient_with_no_data_gets_insufficient_not_error` (Review Focus 5), `test_ada_block_for_each_category` (one assertion per category and its `next_step_key`), `test_known_diabetes_flag` (Review Focus 4), `test_response_has_no_percentage_fields` (no key named `score`, `confidence`, `probability`, `n_models_used`, `delta_score` anywhere in the JSON), `test_doctor_sees_linked_patient_only` (an unlinked doctor gets the existing scope error), `test_ai_block_lists_latest_signal_per_modality_without_affecting_category`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the new response; reuse `_resolve_patient_scope`; compute `ada` live for the patient of the latest assessment (or the single patient in scope when there is no assessment).
- [ ] **Step 4: Run `manage.py test --noinput monitoring` and `make api-schema`** (only if this endpoint is added to `ALLOWED_OPERATIONS`; it is not today, so leave the schema untouched).
- [ ] **Step 5: Commit** `feat(monitoring): ADA and AI blocks in the risk-stratification response`.

### Task 6: FastAPI tier derivation without the tabular model

**Files:**
- Create: `backend/fastapi_ai/monitoring/services/tier.py`
- Modify: `backend/fastapi_ai/monitoring/services/fusion_service.py`, `persistence.py` (`persist_risk_assessment`), `alert_generator.py`
- Test: `backend/fastapi_ai/tests/test_tier.py`, `backend/fastapi_ai/tests/test_alert_agent_gateway.py` (update)

**Interfaces:**
- Produces: `def derive_tier(category: str, *, dr_grade: int = 0, dr_confidence: float = 0.0, ulcer_score: float | None = None, cataract_grade: int = 0, cataract_confidence: float = 0.0) -> dict` returning `{"tier": "low"|"high"|"critical", "reasons": list[str], "override_reason": str | None}`; and `def fetch_glycemic_status(user_id: int) -> dict | None` in `persistence.py` (literal SQL on `monitoring_glycemicstatus`, returns `category`, `tier`, `evidence`).
- `refresh_tier_for_patient` writes `RiskAssessment` with `tier` from `derive_tier`, `score` from the fixed mapping low 0.1, high 0.6, critical 0.95, `confidence` 1.0 (0.0 when the category is `insufficient`), and `drivers` containing `category`, `reasons`, `recommendation` (the ADA next-step text), `override_reason`. No tabular prediction, no `p_tabular`, no `p_tongue` in the tier.

- [ ] **Step 1: Write the failing tests**: `test_derive_tier_from_category` (table in Global Constraints), `test_image_overrides_still_critical` (DR grade 4 at 0.75, grade 3 at 0.75, ulcer 0.50, cataract grade 3 at 0.75 each give `critical`; grade 4 at 0.74 does not), `test_moderate_dr_or_cataract_lifts_low_to_high`, `test_insufficient_category_with_no_status_row_is_low`, `test_alert_prompt_has_no_probability` (the prompt built by `_build_prompt` mentions the category and contains neither "P(diabetes)" nor a percentage).
- [ ] **Step 2: Run to verify they fail**: `pytest -q tests/test_tier.py`, expect FAIL.
- [ ] **Step 3: Implement** `tier.py` (port the override thresholds from `fusion_v11/sanadi_predictor.py` `late_fusion_robust`), rewrite `predict_for_patient` and `refresh_tier_for_patient` to use the status row and `derive_tier`, update the alert prompt to describe the category. If the status row is missing, return the low tier with an `insufficient` category.
- [ ] **Step 4: Run `pytest -q` in `backend/fastapi_ai` and `make contract`**, expect PASS (the contract test validates the new SQL against the migrated schema).
- [ ] **Step 5: Commit** `feat(monitoring): derive risk tier from the ADA category, retire the tabular model call`.

### Task 7: Two cards in the frontend, and the forms

**Files:**
- Create: `frontend/lib/ada-category.ts`, `frontend/lib/ada-category.test.ts`, `frontend/components/monitoring/ada-category-card.tsx`, `frontend/components/monitoring/ai-screening-card.tsx`
- Modify: `frontend/lib/monitoring-api.ts` (`RiskStratification` type), `frontend/app/[locale]/dashboard/monitoring/page.tsx`, `frontend/app/[locale]/signup/page.tsx`, `frontend/app/[locale]/dashboard/profile/page.tsx`, `frontend/messages/en.json`, `fr.json`, `ar.json`
- Delete: `frontend/components/monitoring/risk-stratification-card.tsx`

**Interfaces:**
- Produces in `ada-category.ts`: `type AdaCategory`, `categoryTheme(category: AdaCategory): { tone: "success" | "warning" | "danger" | "muted"; labelKey: string }`, `describeEvidence(item): { kindKey: string; band: "normal" | "prediabetes" | "diabetes" | null }`, `needsFastingContext(profile): boolean`.

- [ ] **Step 1: Write the failing tests** in `ada-category.test.ts`: one assertion per category for `categoryTheme` (`insufficient` muted, `normal` success, `prediabetes` warning, both diabetes-range categories and `known_diabetes` danger), `describeEvidence` band edges (6.4 prediabetes, 6.5 diabetes), `needsFastingContext` true when glucose is set and context is `unknown`.
- [ ] **Step 2: Run `pnpm test ada-category`**, expect FAIL.
- [ ] **Step 3: Implement** the helpers, the two cards (ADA card: category badge, evidence rows with date and source, discordant note, next step text, screening line, meter nudge, "screening aid; a clinician confirms" disclaimer via the existing `AiDisclaimer`; AI card: each signal listed separately with a "does not change your category" note, no combined badge), the new types, the monitoring page wiring (reading data through the hooks in `frontend/lib/queries/`; if the monitoring page still uses a `useEffect` loader for this endpoint, keep that loader as is), the glucose-context `<select>` and diagnosed checkbox in signup and profile (`blood_glucose_context`, `diabetes_diagnosed`), and the strings in all three locale files.
- [ ] **Step 4: Run `pnpm test && pnpm exec tsc --noEmit && pnpm lint`**, expect PASS. Then open `/en/dashboard/monitoring` in the browser pane and check each category by editing the profile.
- [ ] **Step 5: Commit** `feat(frontend): ADA category card and AI screening card`.

### Task 8: Remove the tabular model and update the docs

**Files:**
- Modify: `backend/fastapi_ai/monitoring/fusion_v11/sanadi_predictor.py` (remove `TabularPredictor`, `late_fusion_robust` and constants only if nothing else imports them; first run `git grep -n "sanadi_predictor"` and keep anything the clinic router still imports), `backend/fastapi_ai/monitoring/fusion_v11/sanadi_config.json` (drop `p_tabular`, `p_tongue` weights if the file survives), `backend/ARCHITECTURE.md`, `AGENTS.md`, `backend/fastapi_ai/monitoring/fusion_v11/README_DEPLOYMENT.md`
- The weights in `backend/fastapi_ai/clinic/models/tabular/` are gitignored; leave the files, but remove the `TABULAR_MODEL_PATH` and `TABULAR_FEATURES_PATH` references.
- Test: existing suites

- [ ] **Step 1: Write the failing test** `backend/fastapi_ai/tests/test_no_tabular_model.py`: `git grep` style assertion that `TabularPredictor`, `TABULAR_MODEL_PATH` and `late_fusion_robust` no longer appear in `backend/fastapi_ai` outside tests.
- [ ] **Step 2: Run to verify it fails.**
- [ ] **Step 3: Remove** the dead code and update `AGENTS.md` (one new bullet: the glycemic category is decided by Django `monitoring/glycemic.py`; FastAPI only derives the tier; the tabular model is retired) and `ARCHITECTURE.md`.
- [ ] **Step 4: Run the full verification**: `make test` (Django with `--noinput` if the stale `test_sanadi` database prompts), `make contract`, frontend commands from Global Constraints. All green.
- [ ] **Step 5: Commit** `refactor(monitoring): remove the tabular diabetes model and update docs`; then open a PR from `ada-glycemic-category` and wait for CI.

---

## Self-review notes

- Spec coverage: categories and rules (Task 2); sources, window, context field, diagnosed flag, lab-supersede and confirmation rules (Tasks 1 to 3); meter nudge and screening line (Task 3); downstream tier mapping and alert prompt (Task 6); two cards, no percentage, AI card with no effect on category (Tasks 5 and 7); boundary tests (Task 2); retire the model (Tasks 6 and 8).
- Gap left to the builder, per the spec: card layout, wording, the `score` mapping (set here to 0.1, 0.6, 0.95).
- Known limit: a test aging out of the 365-day window changes the live ADA card immediately, but the persisted tier updates on the next refresh event. A daily recompute is not planned (YAGNI); add `shortcut:` comment in `glycemic_service.refresh_glycemic_status`.
