# Glucose Log and Lab Trends Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Patients log glucose readings and see summary numbers; labs show as per-analyte trends in one unit; very low and sustained high readings alert through coordination; doctors see glucose control on their dashboard; demo patients have realistic data; CSV import comes last.

**Architecture:** All Django (no FastAPI change). A new model and pure-function modules in `monitoring`, views in a new `monitoring/glucose_views.py`, two new coordination signal kinds, two new fields on the doctor dashboard overview, a seed command, and two new tabs on the monitoring page using TanStack Query over the typed client.

**Tech Stack:** Django + DRF + drf-spectacular, Celery (existing), Next.js 16, TanStack Query 5, recharts 3, next-intl, Vitest (node environment).

**Spec:** [docs/superpowers/specs/2026-10-23-glucose-log-and-lab-trends-design.md](../specs/2026-10-23-glucose-log-and-lab-trends-design.md)

## Global Constraints

- Glucose is stored as integer mg/dL, valid 20-600. Target band 70-180 (inclusive). mmol/L = mg/dL / 18.016.
- GMI = 3.31 + 0.02392 x mean mg/dL, only when `count >= 10`. Summary numbers are shares of readings and are always computed over every reading in the window, never over the capped list.
- `glucose_low`: a reading under 54 measured in the last 24 hours, keyed by local date and hour (`%Y-%m-%dT%H`). `glucose_high`: within the 7-day lookback, at least 3 readings over 250 and more than 5 percent of readings over 250, keyed by ISO week (`2026-W43`).
- CSV import (Tasks 12-13, droppable as a pair): at most `settings.UPLOAD_MAX_MB` (10) MB and 60,000 data rows, parsed synchronously. Naive times are read in `TIME_ZONE` (`Africa/Tunis`).
- Writes (`POST`, `DELETE`) are patient-only and touch only `request.user`'s rows. Reads use `users.access.resolve_patient_scope`; the audit resource label comes from the URL name automatically.
- Caregiver signal facts never carry numbers (`coordination/README.md`). Template text carries no values and no dose. Glucose and lab values never go into log lines.
- Django tests: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test <label>` (Docker Desktop running). Never migrate or test against the dev database.
- After any change to `ALLOWED_OPERATIONS` or a documenting serializer, run `make api-schema` and commit the regenerated `frontend/lib/api/schema/django.json` and `frontend/lib/api/django.d.ts`. Views with query parameters declare them with `extend_schema(operation_id=..., parameters=[OpenApiParameter(...)])`, as `DocumentListCreateView.get` does.
- Frontend tests run in Vitest's node environment with no component-testing library; do not add one. Test pure helpers and the exported query/mutation option factories, driven through `QueryObserver` / `MutationObserver` as `lib/queries/documents.test.ts` does. Components are checked in the browser.
- Commit messages carry no AI attribution (no `Co-Authored-By`, no "Generated with").

## Review Focus

- A French lab report giving `Glycémie 1,05 g/L` and `LDL 1,30 g/L` shows 105 and 130 mg/dL, not "skipped" (Task 4).
- Importing a month of history with an old low does not alert anyone; a low from two hours ago does (Tasks 6, 12).
- A 30-day window of monitor data (about 2,900 readings at 15-minute spacing) gives summary numbers over all of them and one chart point per day (Tasks 2-3, checked again by the seed in Task 8).
- Running the seed twice leaves the same data, and it never touches a real patient's readings (Task 8).
- A caregiver or doctor calling any write endpoint gets 403 and nothing changes (Tasks 3, 12).
- An old lab report uploaded after a newer one does not overwrite the profile (Task 5).

## File Structure

| File | Responsibility |
|---|---|
| `backend/django_app/monitoring/models.py` | add `GlucoseReading` |
| `backend/django_app/monitoring/glucose.py` | constants, `summarize`, `daily` (pure) |
| `backend/django_app/monitoring/labs.py` | analyte table, `canonicalize`, `build_trends` |
| `backend/django_app/monitoring/sync.py` | `sync_profile` |
| `backend/django_app/monitoring/glucose_views.py` | glucose and lab-trend views, `single_patient` |
| `backend/django_app/monitoring/api_schemas.py` | documenting serializers |
| `backend/django_app/monitoring/views.py` | dashboard overview fields |
| `backend/django_app/monitoring/management/commands/seed_demo_glucose.py` | demo data |
| `backend/django_app/monitoring/glucose_csv.py` | `parse_glucose_csv` (pure, Task 12) |
| `backend/django_app/coordination/{models,policy,detectors,templates,tasks}.py`, `README.md` | two new kinds |
| `frontend/lib/glucose-api.ts`, `frontend/lib/queries/glucose.ts` | typed calls, option factories, hooks |
| `frontend/lib/glucose-format.ts` | unit conversion, chart shaping, error mapping (pure) |
| `frontend/components/monitoring/glucose-panel.tsx`, `lab-trends-card.tsx` | UI |
| `frontend/lib/dashboard-api.ts`, `frontend/app/[locale]/dashboard/page.tsx` | dashboard fields |

---

### Task 1: GlucoseReading model

**Files:**
- Create: `backend/django_app/monitoring/glucose.py`, `backend/django_app/monitoring/migrations/0011_glucosereading.py` (generated), `backend/django_app/monitoring/tests/test_glucose_model.py`
- Modify: `backend/django_app/monitoring/models.py`, `backend/django_app/monitoring/admin.py`

**Interfaces:**
- Produces: `GlucoseReading(patient, mg_dl, measured_at, context, source, note, import_batch, created_at)`, with these parts:
  - `GlucoseReading.Context`: `fasting, before_meal, after_meal, bedtime, other`, default `other`.
  - `GlucoseReading.Source`: `manual, csv, demo`.
  - `import_batch`: a nullable `UUIDField`.
  - Constants in `monitoring/glucose.py`: `MIN_MG_DL = 20`, `MAX_MG_DL = 600`, `TARGET_LOW = 70`, `TARGET_HIGH = 180`, `SEVERE_LOW = 54`, `VERY_HIGH = 250`.

- [ ] **Step 1: Write failing tests** (users from `coordination.tests.factories`):
  - `test_duplicate_reading_rejected`: the same patient, `measured_at` and `mg_dl` twice raises `IntegrityError`.
  - `test_range_validation`: `full_clean()` raises `ValidationError` for 19 and 601, and passes for 20 and 600.
  - `test_default_order_newest_first`.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_model`. Expected: FAIL (import error).
- [ ] **Step 3:** Add the constants module and the model:
  - `PositiveSmallIntegerField` with Min/MaxValueValidator.
  - `UniqueConstraint(fields=["patient","measured_at","mg_dl"], name="uniq_glucose_reading")`.
  - `Index(fields=["patient","-measured_at"])` and `ordering = ["-measured_at"]`.
  - Register it in admin like the other monitoring models.
  - Run `manage.py makemigrations monitoring -n glucosereading`.
- [ ] **Step 4:** Run the label. Expected: PASS. Then run `manage.py makemigrations --check --dry-run`. Expected: no changes.
- [ ] **Step 5: Commit** `feat(monitoring): add GlucoseReading model`.

### Task 2: Summary and daily numbers

**Files:**
- Modify: `backend/django_app/monitoring/glucose.py`
- Test: `backend/django_app/monitoring/tests/test_glucose_summary.py` (`SimpleTestCase`)

**Interfaces:**
- Produces:
  - `summarize(values: Sequence[int]) -> dict`. Keys are `count, mean_mg_dl, cv_pct, pct_in_range, pct_below_70, pct_below_54, pct_above_180, pct_above_250, gmi`, all rounded to 1 decimal. An empty input gives `count` 0 and `None` elsewhere. `cv_pct` uses the sample SD and is `None` for one reading. `gmi` is `None` when `count < 10`.
  - `daily(readings: Iterable[tuple[datetime, int]]) -> list[dict]`. One `{date: "YYYY-MM-DD", mean, min, max, count}` per local day (`timezone.localtime`), oldest first, with `mean` rounded to 1 decimal.

- [ ] **Step 1: Write failing tests:**
  - `[60,100,100,200,300]` gives `count 5, mean_mg_dl 152.0, cv_pct 64.2, pct_in_range 40.0, pct_below_70 20.0, pct_below_54 0.0, pct_above_180 40.0, pct_above_250 20.0, gmi None`.
  - Ten readings of 154 give `gmi 7.0`.
  - `[]` gives `count 0`.
  - Edges: `[54]` is not below 54, `[70]` and `[180]` are in range, and `[250]` is not above 250.
  - `daily`: readings at 2026-10-22 23:30 and 2026-10-23 00:30 Tunis time fall on two dates. Readings of 100, 150 and 200 on one day give `{mean 150.0, min 100, max 200, count 3}`.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_summary`. Expected: FAIL.
- [ ] **Step 3:** Implement both with the `statistics` module.
- [ ] **Step 4:** Run the label. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): glucose summary and daily numbers`.

### Task 3: Glucose list, add and delete endpoints

**Files:**
- Create: `backend/django_app/monitoring/glucose_views.py`, `backend/django_app/monitoring/api_schemas.py`, `backend/django_app/monitoring/tests/test_glucose_api.py`
- Modify: `backend/django_app/monitoring/urls.py`, `backend/django_app/core/api_schema.py`, the regenerated schema files

**Interfaces:**
- Consumes: Tasks 1-2, `users.access.resolve_patient_scope`.
- Produces:
  - `single_patient(request) -> tuple[int | None, Response | None]` returns one patient id from the scope. It returns 400 `{"detail": "patient_id is required"}` when the scope has more than one patient and none was given, and `(None, None)` for an empty scope.
  - `GlucoseView` (`get`, `post`) at `glucose` (name `glucose`) and `GlucoseDetailView` (`delete`) at `glucose/<int:pk>` (name `glucose-detail`).
  - Serializers: `GlucoseReadingSerializer` (`id, mg_dl, measured_at, context, source, note`), `GlucoseSummarySerializer`, `GlucoseDaySerializer`, `GlucoseListResponseSerializer` (`items, total, summary, daily`) and `GlucoseCreateSerializer`.
  - Operations added: `GET /api/v1/glucose`, `POST /api/v1/glucose` and `DELETE /api/v1/glucose/{id}`.

- [ ] **Step 1: Write failing tests** with `APIClient.force_authenticate`. A verified doctor needs `DoctorProfile(user=doctor, is_verified=True)` plus `link_doctor`.
  - **Writes:** a patient POST of `{"mg_dl": 110, "context": "fasting"}` is 201 and owned by the patient. Doctor and caregiver POSTs are 403 and create nothing. `mg_dl` of 19, 601, `"abc"` or missing is 400, and so is a `measured_at` 10 minutes ahead.
  - **List:** a patient GET returns newest first, with `summary.count` equal to the readings in the window. With 600 readings in the window, `items` has 500 and `summary.count` is 600. `days=5` is 400 and `days=7` is 200.
  - **Scope:** a linked doctor GET with `patient_id` is 200 and adds one `audit.AuditEvent`. An unlinked doctor gets 403. A doctor with two patients and no `patient_id` gets 400.
  - **Delete:** a patient DELETE of their own row is 204. Another patient's row id gives 404 and the row stays.
  - **Schema:** both responses pass `assert_conforms` against their serializers.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_api`. Expected: FAIL.
- [ ] **Step 3:** Implement:
  - The patient-only guard follows `WellnessPlanGenerateView.post`.
  - The window is `measured_at >= now - days`. Fetch `values_list("measured_at", "mg_dl")` once for `summarize` and `daily`, and slice the queryset to 500 for `items`.
  - Parse `measured_at` with `parse_datetime`; naive values become aware in the current timezone.
  - Declare `patient_id` and `days` with `extend_schema`.
  - Add the URL patterns and the operations.
- [ ] **Step 4:** Run the label, then `make api-schema`. Expected: PASS and regenerated schema files.
- [ ] **Step 5: Commit** `feat(monitoring): glucose list, add and delete endpoints`.

### Task 4: Lab normalisation and trends

**Files:**
- Create: `backend/django_app/monitoring/labs.py`, `backend/django_app/monitoring/tests/test_labs.py`
- Modify: `backend/django_app/monitoring/glucose_views.py` (`LabTrendsView`), `api_schemas.py`, `urls.py`, `backend/django_app/core/api_schema.py`, the regenerated schema files

**Interfaces:**
- Consumes: `single_patient` (Task 3).
- Produces:
  - `canonicalize(test_name: str, numeric_value: float | None, unit: str | None) -> tuple[str, float] | None`.
  - `build_trends(labs: Iterable[PatientLabResult]) -> dict` returning `{"analytes": [{analyte, label, unit, series: [{observed_at, value, source_document_id}], latest, direction, target_status}], "skipped": int}`.
  - `LabTrendsView` at `lab-trends` (name `lab-trends`) and `LabTrendsResponseSerializer`.
  - Operation added: `GET /api/v1/lab-trends`.
- Conversions to the canonical unit:

  | Analyte | Canonical unit | From other units |
  |---|---|---|
  | HbA1c | % | mmol/mol: 0.09148 x v + 2.152 |
  | Glucose | mg/dL | mmol/L x 18.016; g/L x 100 |
  | Creatinine | mg/dL | umol/L (also `µmol/L`) / 88.4; mg/L / 10 |
  | LDL, HDL, total cholesterol | mg/dL | mmol/L x 38.67; g/L x 100 |
  | Triglycerides | mg/dL | mmol/L x 88.57; g/L x 100 |
  | uACR | mg/g | mg/mmol x 8.84 |
  | eGFR | mL/min/1.73m2 | no conversion |

- Plausible ranges after conversion: hba1c 3-20, glucose 20-800, creatinine 0.2-15, egfr 1-200, uacr 0-5000, ldl 10-500, hdl 5-150, total_cholesterol 50-600, triglycerides 20-3000.
- Targets: hba1c under 7.0, ldl under 100, triglycerides under 150, egfr 60 or above, uacr under 30; the others are `None`.

- [ ] **Step 1: Write failing tests.**
  - **`canonicalize`** (`SimpleTestCase`):
    - HbA1c: `("HbA1c", 48, "mmol/mol")` gives `("hba1c", ~6.54)`, `("Hémoglobine glyquée", 7.2, "%")` gives `("hba1c", 7.2)`, and `("HbA1c", 7.1, None)` gives `("hba1c", 7.1)`.
    - Glucose: `("Glycémie à jeun", 1.05, "g/L")` gives `("glucose", 105.0)`, and `("Glycémie", 5.5, "mmol/L")` gives `("glucose", ~99.1)`.
    - Creatinine: `("Créatinine", 88.4, "µmol/L")` and `("Créatininémie", 10, "mg/L")` both give `("creatinine", ~1.0)`.
    - Lipids: `("LDL-C", 2.6, "mmol/L")` gives `("ldl", ~100.5)`, `("LDL cholestérol", 1.30, "g/L")` gives `("ldl", 130.0)`, `("HDL Cholesterol", 50, "mg/dL")` gives hdl, `("Cholestérol total", 5.0, "mmol/L")` gives total_cholesterol, and `("Triglycérides", 1.5, "g/L")` gives `("triglycerides", 150.0)`.
    - `None` results: `("Creatinine", 1.0, None)`, `("HbA1c", 48, "%")`, `("Glucose urinaire", 0.5, "g/L")`, `("Vitamin D", 30, "ng/mL")` and a `None` value.
  - **`build_trends`** (DB test): the series is oldest first. HbA1c 7.4 then 6.8 gives `direction "down"` and `target_status "within"`. 7.0 then 7.1 gives `flat`. One point gives `direction None`. A latest value of 7.0 gives `above`. An unconvertible row adds to `skipped`.
  - **View:** a patient GET is 200 and conforms. A doctor with two patients and no `patient_id` gets 400.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_labs`. Expected: FAIL.
- [ ] **Step 3:** Implement:
  - Names: strip accents with `unicodedata`, lowercase, turn non-alphanumerics into spaces, then match aliases word by word. Check `ldl`, `hdl` and `total_cholesterol` before any generic cholesterol alias. A name containing `urine` or `urinaire` never maps to glucose.
  - Units: compare lowercased with spaces removed, and treat `µ` as `u`.
  - Series: the date is `observed_at`, else `created_at`. Keep the 60 most recent points. `flat` means a change under 2 percent between the last two points.
  - Add the operation and regenerate the schemas.
- [ ] **Step 4:** Run the label and `make api-schema`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): normalised lab trends endpoint`.

### Task 5: Profile sync

**Files:**
- Create: `backend/django_app/monitoring/sync.py`, `backend/django_app/monitoring/tests/test_sync.py`
- Modify: `backend/django_app/documents/services/pipeline.py` (end of `_persist_patient_lab_results`), `backend/django_app/monitoring/glucose_views.py` (create view), `backend/django_app/documents/tests/test_pipeline_lab_results.py`

**Interfaces:**
- Consumes: `canonicalize` (Task 4).
- Produces: `sync_profile(patient_id: int) -> None`.
  - It sets `PatientProfile.hba1c_level` to `Decimal(str(round(v, 2)))` of the newest plausible HbA1c lab, by observation date.
  - It sets `blood_glucose_level` to the newest `fasting` reading.
  - It saves only changed fields, and does nothing when the patient has no profile.

- [ ] **Step 1: Write failing tests:**
  - An HbA1c of 8.1 dated 2026-01, created after a 7.0 dated 2026-06, leaves the profile at `Decimal("7.00")`.
  - 48 mmol/mol sets `Decimal("6.54")`.
  - A fasting reading of 105 sets `blood_glucose_level` to 105; an `after_meal` reading of 200 changes nothing.
  - A patient without a profile does not raise.
  - In `test_pipeline_lab_results.py`, persisting a lab report with `HbA1c 7.3 %` updates the profile.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_sync documents.tests.test_pipeline_lab_results`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. Call it at the end of `_persist_patient_lab_results`, which already runs inside the caller's `transaction.atomic`, and from the create view when the reading is fasting.
- [ ] **Step 4:** Run the same labels. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): keep profile HbA1c and fasting glucose current`.

### Task 6: Glucose alerts through coordination

**Files:**
- Create: `backend/django_app/coordination/migrations/0003_alter_coordinationsignal_kind.py` (generated)
- Modify:
  - `backend/django_app/coordination/`: `models.py`, `policy.py`, `detectors.py`, `templates.py`, `tasks.py`, `README.md`
  - `backend/django_app/coordination/tests/`: `test_policy.py`, `test_detectors.py`, `test_service.py`, `test_tasks.py`
  - `backend/django_app/monitoring/glucose_views.py`, `backend/django_app/monitoring/tests/test_glucose_api.py`

**Interfaces:**
- Consumes: `GlucoseReading`, the constants in `monitoring/glucose.py`, `LOOKBACK_DAYS`.
- Produces:
  - Kind `glucose_low` (urgent). Facts: patient and doctor get `{"mg_dl": lowest in that hour}`; the caregiver gets `{"glucose": "very_low"}`.
  - Kind `glucose_high` (notable). Patient and doctor facts: `{"readings_over_250": n, "pct_over_250": p}`.
  - Detectors `detect_glucose_low` and `detect_glucose_high`, added to `DETECTORS`.
  - Urgent title `"Urgent: very low glucose reading"`, placed after `crisis` in `URGENT_TITLES`.
  - The create view enqueues `coordination.tasks.evaluate_task` with `"event"` through `enqueue_after_commit` when the saved reading is under 54 and measured in the last 24 hours.

- [ ] **Step 1: Write failing tests:**
  - **Low detector:**
    - A 50 reading an hour ago gives one `glucose_low`, keyed by its local date and hour, with all three role keys and no number in the caregiver facts.
    - Readings of 50 and 45 in the same hour give one signal with `mg_dl` 45.
    - A 54 gives none, and so does a 50 from 30 hours ago.
  - **High detector:**
    - With 20 readings in the window, three of 251, 260 and 300 give one `glucose_high` keyed by ISO week.
    - Two such readings give none, and so do three readings of exactly 250.
    - Three over 250 among 288 readings give none.
  - **`test_policy.py`:** the urgent set includes `glucose_low`, and every `(kind, role)` in `AUDIENCES` has a `templates.TEXT` entry.
  - **`test_service.py`:** an event run for a patient with a recent 50 creates a `critical` patient `HealthAlert` (compose patched to templates, as the existing tests do).
  - **`test_tasks.py`:** `urgent_sweep` re-enqueues a patient with an unsent recent low.
  - **View:** patch `coordination.tasks.evaluate_task.delay` and use `captureOnCommitCallbacks(execute=True)`. A POST of 50 enqueues once; a POST of 110 does not.
- [ ] **Step 2:** Run `manage.py test coordination monitoring.tests.test_glucose_api`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement:
  - Add the `Kind` choices and the `LEVELS`, `AUDIENCES` and `URGENT_TITLES` entries.
  - Add the templates:
    - The patient low line tells the patient to follow their care team's low blood sugar plan and to contact the care team.
    - The doctor and caregiver low lines follow the style of the existing ones.
    - The high lines say readings have been running very high and are worth reviewing.
    - No numbers and no dose anywhere.
  - Add the detectors and the view's enqueue call.
  - Extend `urgent_sweep` to patients with a reading under 54 in the last 24 hours whose hour key is not in `_sent_keys("glucose_low")`.
  - Add the two rows to the `README.md` table.
  - Run `manage.py makemigrations coordination`.
- [ ] **Step 4:** Run the same labels, then `manage.py test coordination monitoring`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(coordination): glucose low and high signals`.

### Task 7: Glucose control on the doctor dashboard

**Files:**
- Modify: `backend/django_app/monitoring/views.py` (`DashboardOverviewView`), `frontend/lib/dashboard-api.ts`, `frontend/app/[locale]/dashboard/page.tsx`, `frontend/messages/en.json`, `fr.json`, `ar.json`
- Test: `backend/django_app/monitoring/tests/test_dashboard_glucose.py`

**Interfaces:**
- Consumes: `summarize` (Task 2), the constants.
- Produces: each `recent_patients` item gains `glucose_pct_in_range: float | null` (14 days) and `lows_7d: int` (readings under 54 in 7 days). The matching fields go on the `recent_patients` type in `dashboard-api.ts`.

- [ ] **Step 1: Write failing tests:**
  - A verified doctor with a linked patient who has a risk assessment and 10 readings in 14 days (7 of them in 70-180) gets `glucose_pct_in_range 70.0`.
  - Two readings under 54 in the last 7 days and one from 10 days ago give `lows_7d 2`.
  - A patient with no readings gets `null` and `0`.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_dashboard_glucose`. Expected: FAIL.
- [ ] **Step 3:** Implement with one `values_list` query over the listed patients (at most 5), grouped in Python. On the dashboard page, show "In range N%" in each patient row (nothing when `null`) and a "N lows this week" badge when `lows_7d > 0`. Add the strings to all three message files.
- [ ] **Step 4:** Run the label, then `cd frontend && pnpm lint && pnpm exec tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(dashboard): glucose control per patient on the doctor overview`.

### Task 8: Demo data seed

**Files:**
- Create: `backend/django_app/monitoring/management/commands/seed_demo_glucose.py`, `backend/django_app/monitoring/tests/test_seed_demo_glucose.py`
- Modify: `deploy/README.md` (one line: run `python manage.py seed_demo_glucose` in the `django_app` container after `generate_synthetic_datasets`, and again before each demo)

**Interfaces:**
- Consumes: `GlucoseReading.Source.DEMO`, `sync_profile` (Task 5), `build_trends` (Task 4) in its test.
- Produces: the command `seed_demo_glucose`, seeding `patient.synthetic.1` to `.3` per the spec's demo-data table.
  - It is deterministic (`random.Random(2026)`) and times everything relative to now.
  - Lab rows hang off one `MedicalDocument` per patient: `original_filename="demo-lab-history.pdf"`, `storage_path=f"demo/patient_{pk}/labs.pdf"`, completed status. It is fetched or created by `storage_path`.
  - Re-running deletes that patient's `source=demo` readings and that document's labs first, then writes them again.
  - It creates a `PatientProfile` (type 2) if missing, then calls `sync_profile`.
  - If `patient.synthetic.1` is missing, it raises `CommandError` saying to run `generate_synthetic_datasets` first.

- [ ] **Step 1: Write failing tests** (create the three users directly; the synthetic command is not needed in the test):
  - **Readings:**
    - After `call_command("seed_demo_glucose")`, patient 1 has 15-minute readings over 30 days (2,880 ± 10), at least one under 54 in the last 24 hours, and `summarize` gives `pct_in_range` between 65 and 85.
    - Patient 2 meets the `glucose_high` rule: `detect_glucose_high` returns one signal.
  - **Labs:** patient 3's `build_trends` shows HbA1c `direction "down"` with `skipped 0`, and patient 2's includes an LDL converted from g/L.
  - **Idempotent:** running it twice leaves the same reading and lab counts.
  - **Other data:** a `manual` reading on patient 1 survives a re-run.
  - **Profile:** after seeding, patient 3's `hba1c_level` equals the newest seeded HbA1c.
  - **Missing users:** without the users it raises `CommandError`.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_seed_demo_glucose`. Expected: FAIL.
- [ ] **Step 3:** Implement. Generate readings with a daily curve (lower overnight, higher after meals) plus noise, clamped to 40-400. Insert the patient-1 low as a fixed reading 8 hours before now. Use `bulk_create(batch_size=1000)` inside `transaction.atomic`.
- [ ] **Step 4:** Run the label. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): demo glucose and lab seed`.

### Task 9: Frontend data layer

**Files:**
- Create: `frontend/lib/glucose-api.ts`, `frontend/lib/queries/glucose.ts`, `frontend/lib/queries/glucose.test.ts`, `frontend/lib/glucose-format.ts`, `frontend/lib/glucose-format.test.ts`
- Modify: `frontend/lib/queries/keys.ts`

**Interfaces:**
- Consumes: the regenerated types for the Task 3-4 operations.
- Produces:
  - `glucose-api.ts`: `listGlucose(patientId, days)`, `addGlucose(body)`, `deleteGlucose(id)`, `getLabTrends(patientId)`.
  - `keys.ts`: `glucoseKeys.all(patientId)`, `glucoseKeys.list(patientId, days)`, `labTrendKeys.list(patientId)`.
  - `queries/glucose.ts`: the option factories `glucoseListQueryOptions(patientId, days)`, `labTrendsQueryOptions(patientId)`, `addGlucoseOptions(client, patientId)` and `deleteGlucoseOptions(client, patientId)`. Each mutation invalidates `glucoseKeys.all(patientId)` on success. The hooks `useGlucose`, `useLabTrends`, `useAddGlucose` and `useDeleteGlucose` wrap them. There is no polling.
  - `glucose-format.ts`: `type GlucoseUnit = 'mgdl' | 'mmol'`, `toDisplay(mgdl, unit)` (mmol to 1 decimal), `fromDisplay(value, unit)` (to an integer mg/dL), `loadUnit()` / `saveUnit(u)` (localStorage inside try/catch, default `mgdl`), and `toChartPoints(daily, unit)` (converts mean, min and max).

- [ ] **Step 1: Write failing tests:**
  - **Units:** `toDisplay(180,'mmol')` is 10, `toDisplay(100,'mmol')` is 5.6, `fromDisplay(5.6,'mmol')` is 101, and `mgdl` is the identity both ways. `loadUnit()` returns `mgdl` when `localStorage` throws.
  - **Chart:** `toChartPoints` converts every field.
  - **Query options** (following `documents.test.ts`): the keys contain the patient id and `days`. A successful `addGlucoseOptions` mutation invalidates that patient's 7-day and 30-day lists and leaves another patient's untouched.
- [ ] **Step 2:** Run `cd frontend && pnpm exec vitest run lib/glucose-format.test.ts lib/queries/glucose.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the same command and `pnpm exec tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): glucose and lab trend data layer`.

### Task 10: Glucose panel

**Files:**
- Create: `frontend/components/monitoring/glucose-panel.tsx`
- Modify:
  - `frontend/app/[locale]/dashboard/monitoring/page.tsx`: a "Glucose" tab using the page's `patientId`, with `canWrite` set to `user?.role === 'patient'`.
  - `frontend/messages/en.json`, `fr.json`, `ar.json` (under `monitoring`).

**Interfaces:**
- Consumes: Task 9.
- Produces: `<GlucosePanel patientId={string} canWrite={boolean} />`, with an `importSlot?: ReactNode` prop where Task 13 mounts the import UI.

- [ ] **Step 1:** Build the panel:
  - A 7/14/30-day switch.
  - Summary tiles. Labels say "of readings", and the GMI tile shows only when GMI is present, labelled as an estimate.
  - A recharts chart of `toChartPoints(daily)`: a mean line, a min-max area and a 70-180 reference band, with an `aria-label` that summarises it.
  - The latest readings list, with delete when `canWrite`.
  - An add form: value in the chosen unit, context, and a time that defaults to now. It sends `fromDisplay(...)` and an ISO time.
  - The unit toggle, plus loading, empty and error states.
  - All strings in all three message files.
- [ ] **Step 2:** Run `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit`. Expected: PASS.
- [ ] **Step 3:** Check it in the browser (`preview_start` for the frontend with the backend up and the seed loaded).
  - As `patient.synthetic.1`: see the month of data and the low, add a reading, switch units.
  - As `doctor.synthetic`: pick the patient and confirm there are no write controls. Also see the dashboard column from Task 7.
  - Note anything not checked for the PR description.
- [ ] **Step 4: Commit** `feat(frontend): glucose panel on the monitoring page`.

### Task 11: Lab trends card

**Files:**
- Create: `frontend/components/monitoring/lab-trends-card.tsx`
- Modify: `frontend/app/[locale]/dashboard/monitoring/page.tsx` (a "Lab trends" tab), `frontend/messages/en.json`, `fr.json`, `ar.json`

**Interfaces:**
- Consumes: `useLabTrends` (Task 9).
- Produces: `<LabTrendsCard patientId={string} />`.

- [ ] **Step 1:** Build the card:
  - One row per analyte: a small recharts line with an `aria-label`, the latest value and unit, a direction arrow with a text label, and the target status worded as "general target, ask your care team".
  - An "N results could not be read" note when `skipped > 0`.
  - Loading, empty and error states.
  - All strings in all three message files.
- [ ] **Step 2:** Run `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build`. Expected: PASS.
- [ ] **Step 3:** Check it in the browser with seeded patients 2 and 3. Note what was not checked.
- [ ] **Step 4: Commit** `feat(frontend): lab trends on the monitoring page`.

### Task 12: CSV import backend (droppable with Task 13)

**Files:**
- Create: `backend/django_app/monitoring/glucose_csv.py`, `backend/django_app/monitoring/tests/test_glucose_csv.py`, `backend/django_app/monitoring/tests/fixtures/libreview_patient.csv`, `dexcom_clarity.csv`
- Modify: `backend/django_app/monitoring/glucose_views.py`, `api_schemas.py`, `urls.py`, `backend/django_app/core/api_schema.py`, `test_glucose_api.py`, the regenerated schema files

**Interfaces:**
- Consumes: `sync_profile` (Task 5), the enqueue rule (Task 6).
- Produces:
  - `parse_glucose_csv(data: bytes, date_order: str | None = None) -> ParsedCsv`. `ParsedCsv` is a dataclass `(rows: list[tuple[datetime, int]], rejected: int, errors: list[str])` with naive datetimes.
  - Exceptions `AmbiguousDateOrder`, `CsvUnreadable` and `CsvTooLarge`, all `ValueError` subclasses with safe messages.
  - `GlucoseImportView` at `glucose/import`. It takes a multipart `file` and an optional `date_order` (`dmy` or `mdy`). It returns 200 `{batch, imported, skipped_duplicate, rejected, errors}`, or 400 with a `detail` of `ambiguous_date_order`, `file_too_large` or `unreadable_csv`.
  - `GlucoseImportUndoView` at `glucose/import/<uuid:batch>` (delete, 204).
  - Serializers `GlucoseImportRequestSerializer` (multipart, like `DocumentUploadSerializer`) and `GlucoseImportResultSerializer`.
  - Operations added: `POST /api/v1/glucose/import` and `DELETE /api/v1/glucose/import/{batch}`.

- [ ] **Step 1:** Write the two fixture files from the headers the spec records.
  - LibreView: one metadata line, then `Device,Serial Number,Device Timestamp,Record Type,Historic Glucose mg/dL,Scan Glucose mg/dL,...`. Rows with Record Type 0 fill Historic, and rows with Record Type 1 fill Scan.
  - Clarity: `Index,Timestamp (YYYY-MM-DDThh:mm:ss),Event Type,...,Glucose Value (mg/dL)`, with a few non-`EGV` rows and one `Low` value.
  - Put a comment at the top of the test module: the layouts come from the University of Michigan example page, not vendor docs, and should be checked against a real export.
- [ ] **Step 2: Write failing tests.**
  - **Parser:**
    - Both fixtures parse with the expected row counts: non-`EGV` rows are skipped and `Low` is rejected.
    - An ISO time `2026-10-01T08:30:00` parses.
    - A BOM, CRLF, a `;` delimiter and a `5,6` value under a `mmol/L` header give 101.
    - `13-01-2026 08:00` resolves day-first. A file whose only dates are `03-04-2026 08:00` raises `AmbiguousDateOrder`; with `date_order="dmy"` it gives 3 April.
    - `High`, blank, `15` and `700` count in `rejected`, with at most 10 `errors`.
    - No recognisable header raises `CsvUnreadable`, and 60,001 data rows raise `CsvTooLarge`.
  - **Views:**
    - A 3-row file gives `imported 3` and a `batch`; the same file again gives `imported 0, skipped_duplicate 3`.
    - `DELETE glucose/import/<batch>` removes those 3 and leaves a manual reading. Another patient's batch deletes nothing.
    - A caregiver import is 403, and a body over 10 MB is 400 `file_too_large`.
    - An import with two lows from the last 24 hours enqueues coordination once. An import whose only low is 3 days old does not.
    - An import with a fasting row calls `sync_profile`.
    - Both responses conform.
- [ ] **Step 3:** Run both labels. Expected: FAIL.
- [ ] **Step 4:** Implement with the `csv` module:
  - Decode `utf-8-sig`, falling back to `latin-1`. Use `csv.Sniffer().sniff(sample, delimiters=",;\t")`, falling back to `,`.
  - Detect the header, pick the glucose column and filter to `EGV` rows as the spec says. Infer the day/month order from all dates in the file.
  - In the view, check `file.size` against `UPLOAD_MAX_MB` before reading and make times aware in the current timezone. Insert with `bulk_create(..., ignore_conflicts=True, batch_size=1000)` under one new `uuid4` batch; `imported` is the row-count difference.
  - Add the operations and regenerate the schemas.
- [ ] **Step 5:** Run the labels and `make api-schema`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(monitoring): glucose CSV import with undo`.

### Task 13: CSV import UI

**Files:**
- Create: `frontend/components/monitoring/glucose-import.tsx`
- Modify: `frontend/lib/glucose-api.ts`, `frontend/lib/queries/glucose.ts`, `frontend/lib/glucose-format.ts`, both `.test.ts` files, `frontend/app/[locale]/dashboard/monitoring/page.tsx` (pass `<GlucoseImport />` as `importSlot` when `canWrite`), the three message files

**Interfaces:**
- Consumes: Task 12 operations, Task 9 keys.
- Produces:
  - `importGlucoseCsv(file, dateOrder?)` (multipart via `bodySerializer`, like `uploadDocument`) and `undoGlucoseImport(batch)`.
  - `importGlucoseOptions(client, patientId)` and `undoImportOptions(client, patientId)`, each invalidating `glucoseKeys.all(patientId)`, plus the hooks `useImportGlucose` and `useUndoImport`.
  - `importErrorKind(err): 'ambiguous_date_order' | 'file_too_large' | 'unreadable_csv' | 'other'`, which reads `detail` the way `lib/error-detail.ts` does.
  - `<GlucoseImport patientId />`.

- [ ] **Step 1: Write failing tests:**
  - `importErrorKind` maps each detail string, and anything else to `other`.
  - A successful `importGlucoseOptions` mutation invalidates that patient's lists.
- [ ] **Step 2:** Run the Vitest command from Task 9. Expected: FAIL.
- [ ] **Step 3:** Implement:
  - A file picker.
  - On `ambiguous_date_order`, a day-first / month-first choice, then resubmit with it.
  - After a success, the counts and an "Undo this import" button.
  - A clear message for each other error kind.
  - All strings in all three message files.
- [ ] **Step 4:** Run `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build`, then check in the browser: import both fixtures as a patient and undo one. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): glucose CSV import with undo`.

### Task 14: Docs and full verification

**Files:**
- Modify:
  - `AGENTS.md`: a D1 line in the roadmap list, linking the spec and plan.
  - `docs/superpowers/specs/2026-10-23-diabetes-depth-design.md`: mark D1 as planned and link it. Its D1 bullet still says the import is a Celery task; correct it to synchronous, and add the demo seed and the dashboard column.

- [ ] **Step 1:** Update the docs. Run `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_doc_paths.py -q`. Expected: PASS.
- [ ] **Step 2:** Run the full checks:
  - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test`
  - `cd backend && .venv/Scripts/python.exe -m ruff check .`
  - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
  - `make contract`
  - `make api-schema`, then `git status` must show no schema drift
  - the frontend command from Task 13

  Expected: all green. Summarise any failure instead of pasting raw pytest output.
- [ ] **Step 3: Commit** `docs: record D1 glucose log and lab trends`.
- [ ] **Step 4:** Push `diabetes-d1-glucose-labs` and open the PR. The description carries no AI attribution and lists what was and was not checked in the browser. Merge only after CI is green. If Tasks 12-13 were dropped, the description says so.
