# ADA Category Follow-ups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the follow-ups left after the ADA glycemic category merge: remove the last meaningless percentages, stop a false "confirmed" from undated lab reports, fix existing patients whose profile values have no date, repair the nutrition HbA1c hole, and clear the dead code, dependencies and test gaps the reviews listed.

**Architecture:** Small independent changes on the existing Django classifier (`monitoring/glycemic*.py`), the monitoring and dashboard views, FastAPI alert text, and the Next.js dashboard. No new subsystem. Tasks are ordered by patient-safety value; Tasks 1, 2 and 4 change classification inputs and carry a decision flagged for the owner.

**Tech Stack:** Django 5 + DRF, FastAPI, Next.js 16 + next-intl + Vitest, uv workspace.

**Spec:** [docs/superpowers/specs/2026-10-24-ada-glycemic-category-design.md](../specs/2026-10-24-ada-glycemic-category-design.md)

## Global Constraints

- Everything in the ADA spec's rules stays: bands HbA1c 5.7/6.5, FPG 100/126, 2hPG 140/200; 365-day window; "Diabetes (confirmed)" needs two lab-sourced results; profile values never confirm; random glucose and meter readings never classify.
- No percentage or probability of diabetes on any screen, including the doctor dashboard (Task 3).
- Repo rules (AGENTS.md): branch `ada-followups` cut from `main`; conventional commits, no AI attribution; FastAPI SQL literal; migrations generated, never run against the dev database in tests; run `make api-schema` and commit when serializers or FastAPI routes change; dependencies change only with `uv remove --package sanadi-fastapi <name>` run in `backend/`, then commit `backend/uv.lock`.
- Commands: Django `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test --noinput <label>`; FastAPI `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider <path>`; `make contract`; frontend `cd frontend && pnpm test && pnpm exec tsc --noEmit && pnpm lint`.

## Decisions needed from the owner (each task states its default)

1. **Undated lab reports (Task 1):** default is that an undated lab result counts for the category but never toward confirmation.
2. **Existing profile values with no date (Task 2):** your own HbA1c 5.5 and glucose 138 are ignored today because `glycemic_values_updated_at` is null. Default: show a prompt on the card asking the patient to re-save the values, and do not guess a date.
3. **Screening-history percentages (Task 3):** default is to keep per-image model scores but label them "image model output, not a diagnosis".
4. **Pushing the older rewritten branches and the author email (Task 8):** your call; the plan only lists the commands.

## Review Focus

1. Two uploads of the same undated report must not read as "Diabetes (confirmed)" (Task 1).
2. A patient whose profile values pre-date this feature sees a clear prompt, not a silent "Insufficient data" (Task 2).
3. The doctor dashboard shows tier counts and a tier-over-time series with no `%` and no averaged score (Task 3).
4. Nutrition planning uses the newest lab HbA1c when the profile has none or an older one (Task 4).
5. Removing the dead predictor and the two dependencies must not break the FastAPI image build or the lock check (Task 6).

---

### Task 1: Undated lab results never confirm

**Files:**
- Modify: `backend/django_app/monitoring/glycemic.py`, `backend/django_app/monitoring/glycemic_inputs.py`
- Test: `backend/django_app/monitoring/tests/test_glycemic.py`, `backend/django_app/monitoring/tests/test_glycemic_inputs.py`

**Interfaces:**
- Produces: `Test.dated: bool = True` (new last field with a default, so existing constructors keep working); `gather_tests` sets `dated=False` for a lab row whose `observed_at` is null (the date then falls back to `created_at` as today); `classify` counts undated results for the category but excludes them when deciding `diabetes_confirmed`.

- [ ] **Step 1: Write the failing tests**: `test_undated_lab_results_never_confirm` (two lab HbA1c 6.6 with `dated=False` on different dates give `diabetes_unconfirmed`); `test_one_dated_and_one_undated_lab_do_not_confirm`; `test_two_dated_labs_still_confirm`; and in the inputs tests `test_lab_row_without_observed_at_is_marked_undated` (also covering the same report uploaded twice on two days).
- [ ] **Step 2: Run them to see them fail**: `manage.py test --noinput monitoring.tests.test_glycemic monitoring.tests.test_glycemic_inputs`, expect FAIL.
- [ ] **Step 3: Implement** the `dated` field, set it in `gather_tests`, and require two dated lab-sourced diabetes-band results in `classify`. Add a card note (one locale key in en/fr/ar, `monitoring.ada.undatedNote`) shown when any counted result is undated: "Some results have no test date. Add the date from your report to confirm." Return `undated: bool` in `current_status` and the `ada` block.
- [ ] **Step 4: Run to verify they pass** plus `manage.py test --noinput monitoring users documents`.
- [ ] **Step 5: Commit** `fix(monitoring): undated lab results count for the category but never confirm`.

### Task 2: Existing profile values without a date

**Files:**
- Modify: `backend/django_app/monitoring/glycemic_service.py` (add `undated_profile_values` to `current_status`), `backend/django_app/monitoring/views.py` (pass it in the `ada` block), `frontend/lib/monitoring-api.ts`, `frontend/lib/ada-category.ts`, `frontend/components/monitoring/ada-category-card.tsx`, `frontend/messages/{en,fr,ar}.json`
- Test: `backend/django_app/monitoring/tests/test_glycemic_service.py`, `frontend/lib/ada-category.test.ts`

**Interfaces:**
- Produces: `current_status(...)["undated_profile_values"]: bool` true when the profile has an HbA1c or a typed glucose but `glycemic_values_updated_at` is null; the card shows "Your saved HbA1c/glucose have no date. Open your profile and save them again to use them." with a link to the profile page. No date is guessed and no existing row is rewritten.

- [ ] **Step 1: Write the failing tests**: backend `test_flag_true_when_profile_values_have_no_timestamp`, `test_flag_false_after_values_are_resaved`; frontend `needsProfileResave(ada)` helper test.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** the flag, the response field and type, the card prompt and the three locale strings.
- [ ] **Step 4: Run the Django monitoring suite and `pnpm test && pnpm exec tsc --noEmit && pnpm lint`.**
- [ ] **Step 5: Commit** `feat(monitoring): prompt patients whose saved glycemic values have no date`.

### Task 3: Doctor dashboard without fake percentages

**Files:**
- Modify: `backend/django_app/monitoring/views.py` (the dashboard overview around the `avg_risk_score` and `risk_score` fields, lines ~251-314), `frontend/lib/dashboard-api.ts`, `frontend/app/[locale]/dashboard/page.tsx`, `frontend/components/dashboard/health-trend-chart.tsx`, `frontend/components/monitoring/screening-history-tab.tsx`
- Test: `backend/django_app/monitoring/tests/test_dashboard_overview.py` (create), `frontend/lib/dashboard-api.test.ts` if types are tested

**Interfaces:**
- Produces: the overview response drops `avg_risk_score` and each trend point's `risk_score`/confidence; adds `stats.tier_counts: {low, high, critical}` (latest assessment per patient in scope) and `trend[]` points of `{date, low, high, critical}` counts. The home page shows three tier tiles and a stacked tier-over-time chart; the screening-history tab labels per-image scores "image model output, not a diagnosis" (default for owner decision 3).

- [ ] **Step 1: Write the failing tests**: `test_overview_has_tier_counts_and_no_average_score` (walk the JSON for `avg_risk_score`, `risk_score`, `confidence`), `test_trend_points_count_patients_per_tier_per_day`, `test_scope_is_unchanged_for_doctor_and_caregiver`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** the view and type changes, the tiles and the chart (reuse `tierStep`/tier labels from `lib/ada-category.ts`), and the screening-history note with en/fr/ar strings.
- [ ] **Step 4: Run Django `monitoring clinical` suites and the frontend commands.**
- [ ] **Step 5: Commit** `feat(dashboard): show tier counts instead of an averaged risk score`.

### Task 4: Nutrition planner reads the newest lab HbA1c

**Files:**
- Modify: `backend/django_app/nutrition/views.py` (~lines 95-112, the `hba1c` and `last_glucose` fields of the planner context), `backend/django_app/monitoring/glycemic_inputs.py` (add `latest_lab_value(patient_id, kind) -> float | None`)
- Test: `backend/django_app/nutrition/tests/test_planner_context.py` (create or extend the existing nutrition test module)

**Interfaces:**
- Produces: `latest_lab_value(patient_id: int, kind: Kind) -> float | None` returning the newest in-window lab result of that kind (reusing `canonicalize`); the planner context uses `max by date` between the profile HbA1c and the lab value, never a meter reading, and stays `None` when neither exists. The planner's `last_glucose` keeps using the profile value only.

- [ ] **Step 1: Write the failing tests**: `test_planner_uses_newer_lab_hba1c`, `test_planner_prefers_newer_profile_value`, `test_planner_hba1c_none_without_data`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** the helper and the context change.
- [ ] **Step 4: Run `manage.py test --noinput nutrition monitoring`.**
- [ ] **Step 5: Commit** `fix(nutrition): use the newest lab HbA1c now that the profile no longer syncs`.

### Task 5: Alert wording and small classifier edges

**Files:**
- Modify: `backend/fastapi_ai/monitoring/services/persistence.py` (fallback titles ~lines 285-296), `backend/django_app/monitoring/glycemic_inputs.py` (`is_ogtt_name` two-hour spellings), `docs/superpowers/specs/2026-10-24-ada-glycemic-category-design.md` (near-cutoff wording)
- Test: `backend/fastapi_ai/tests/test_monitoring_persistence.py`, `backend/django_app/monitoring/tests/test_glycemic_inputs.py`

**Interfaces:**
- Produces: fallback alert titles "Risk level changed to HIGH" / "Urgent: risk level CRITICAL" (no "diabetes risk classified" wording; no percentage); `is_ogtt_name` accepts the two-hour spellings "OGTT 2 hours", "OGTT 2hr", "OGTT 2-hour" and "75 g" written with a space, and still rejects T30, T60, 1h; the spec text for `near_cutoff` is changed to the implemented fixed ranges (HbA1c 6.2-6.4, FPG 120-125, OGTT2H 190-199).

- [ ] **Step 1: Write the failing tests**: alert-title assertions for the three tiers in `_build_alert_content`; inputs tests for the new spellings and for "OGTT 1 hour" staying `None`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** the three changes.
- [ ] **Step 4: Run the FastAPI suite and `manage.py test --noinput monitoring`.**
- [ ] **Step 5: Commit** `fix(monitoring): neutral alert titles and more OGTT two-hour spellings`.

### Task 6: Remove dead code and unused dependencies

**Files:**
- Delete: `backend/fastapi_ai/monitoring/fusion_v11/` (confirm with `git grep -n "fusion_v11" -- backend frontend deploy .github Makefile` that nothing imports it; the earlier review found only a comment at `backend/fastapi_ai/clinic/router.py:231`)
- Modify: `backend/fastapi_ai/clinic/router.py` (reword that comment), `backend/fastapi_ai/pyproject.toml` and `backend/uv.lock` via `uv remove`, `backend/ARCHITECTURE.md`
- Test: `backend/fastapi_ai/tests/test_no_tabular_model.py` (extend: `fusion_v11` and `lightgbm` absent)

**Interfaces:**
- Produces: no `fusion_v11` directory; `joblib` and `lightgbm` removed from `sanadi-fastapi` only if `git grep -nE "^import joblib|from joblib|lightgbm"` finds no other user (keep `joblib` if anything else imports it); `uv lock --check` clean.

- [ ] **Step 1: Write the failing test** extension and confirm it fails.
- [ ] **Step 2: Delete** the directory, reword the router comment, run `cd backend && uv remove --package sanadi-fastapi lightgbm` (and `joblib` if unused), commit the lock.
- [ ] **Step 3: Verify**: `cd backend && uv lock --check`; the FastAPI suite; `make contract`; build the FastAPI image if Docker is up (`docker compose build fastapi_ai`).
- [ ] **Step 4: Update** `ARCHITECTURE.md` mentions of the removed module.
- [ ] **Step 5: Commit** `chore: remove the dead fusion_v11 predictor and the unused lightgbm dependency`.

### Task 7: Review leftovers and card tests

**Files:**
- Modify: `backend/django_app/documents/views.py` (validate `blood_glucose_context` before any save), `backend/django_app/documents/api_schemas.py:111` (stray space), `backend/django_app/monitoring/views.py` (filter `previous` to the current assessment's patient; `ai` block `distinct("modality")`; replace the `KeyError` on an unknown category with `.get(..., "add_tests")`), `frontend/components/monitoring/ada-category-card.tsx` (disclaimer in loading, error and empty shells; merge the duplicated `Shell` header), `frontend/messages/*.json` (delete the dead old risk-card keys)
- Test: `backend/django_app/monitoring/tests/test_risk_stratification.py`, `backend/django_app/users/tests/test_glycemic_profile.py`, `backend/django_app/monitoring/tests/test_glycemic_inputs.py` (age-35 and BMI-25 boundaries; Feb 29 safe `born` helper), `frontend/components/monitoring/ada-category-card.test.tsx` (create, if a React Testing Library setup exists in `vitest.config.ts`; otherwise skip the render tests and say so)

**Interfaces:**
- Produces: PATCH with an invalid context and a changed username returns 400 with the username unchanged; `previous` and `trend` never mix patients in a multi-patient doctor scope; the ADA card renders the disclaimer in every state, hides the band for `known_diabetes`, and shows the screening line only when `suggested` is true and the category allows it.

- [ ] **Step 1: Write the failing tests** for each bullet above.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** the changes.
- [ ] **Step 4: Run all Django suites touched, `make api-schema` (commit if it changes), the frontend commands.**
- [ ] **Step 5: Commit** `fix: tidy the risk response scope, card states and test gaps from the ADA reviews`.

### Task 8: Ship it

**Files:** none (git and GitHub only; this task is the owner's call and runs only after their go-ahead).

- [ ] **Step 1:** `git push origin main` (a normal push; `origin/main` already holds the rewritten history), then open a PR for `ada-followups` after Tasks 1-7 with a description that lists the decisions taken.
- [ ] **Step 2:** Watch CI to green with the ccd_pr tools (do not poll with a loop).
- [ ] **Step 3 (owner decision):** push the four other rewritten local branches (`chore/repo-structure`, `fix/review-quick-bugs`, `stack-refresh`, `claude/stoic-maxwell-e202c4`) with `git push --force-with-lease origin <branch>` only if the owner wants them on GitHub; and, only if the owner asks, rewrite author emails (`yessine.hakim@esprit.tn`) with a new history rewrite plus force-push.
- [ ] **Step 4:** a native speaker reviews `fr.json` and `ar.json` (`monitoring.ada.*`, `monitoring.aiScreening.*`, `common.glucoseContext.*`); open the monitoring page in Arabic to check right-to-left layout in the browser pane.
- [ ] **Step 5:** after merge, run `backfill_glycemic_status` once on each deployed database (and `--ping` if tiers should refresh immediately).

---

## Self-review notes

- Spec coverage: each follow-up from the merge summary has a task: undated duplicates (1), pre-feature profile values (2), doctor dashboard and screening-history percentages (3), nutrition HbA1c (4), alert titles and OGTT spellings and the near-cutoff spec text (5), dead predictor and dependencies (6), deferred minors and card tests (7), push, CI, translations, RTL, backfill in other environments (8).
- Known risk: Task 1 changes `Test` (a frozen dataclass used by Tasks 2-4 code); the default value keeps every existing constructor valid.
- Left to the builder: the exact chart type on the dashboard, the wording of the new strings, and whether a React Testing Library setup exists.
