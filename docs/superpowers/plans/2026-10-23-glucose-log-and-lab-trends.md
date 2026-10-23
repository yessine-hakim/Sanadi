# Glucose Log and Lab Trends Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Patients log glucose readings and see summary numbers; labs show as per-analyte trends in one unit; very low and sustained high readings alert through coordination; the profile stays current.

**Architecture:** All Django (no FastAPI change). A new model and pure-function modules in `monitoring`, views in a new `monitoring/glucose_views.py`, two new coordination signal kinds, and two new tabs on the monitoring page using TanStack Query over the typed client.

**Tech Stack:** Django + DRF + drf-spectacular, Celery (existing), Next.js 16, TanStack Query 5, recharts 3, next-intl, Vitest (node environment).

**Spec:** [docs/superpowers/specs/2026-10-23-glucose-log-and-lab-trends-design.md](../specs/2026-10-23-glucose-log-and-lab-trends-design.md)

## Global Constraints

- Glucose is stored as integer mg/dL, valid 20-600. Target band 70-180 (inclusive). mmol/L = mg/dL / 18.016.
- GMI = 3.31 + 0.02392 x mean mg/dL, only when `count >= 10`. Summary numbers are shares of readings and are always computed over every reading in the window, never over the capped list.
- `glucose_low`: a reading under 54 measured in the last 24 hours; key is the local date and hour (`%Y-%m-%dT%H`). `glucose_high`: within the 7-day lookback, at least 3 readings over 250 and more than 5 percent of readings over 250; key is the ISO week (`2026-W43`).
- CSV import: at most `settings.UPLOAD_MAX_MB` (10) MB and 60,000 data rows, parsed synchronously; naive times are read in `TIME_ZONE` (`Africa/Tunis`).
- Writes (`POST`, `DELETE`) are patient-only and touch only `request.user`'s rows. Reads use `users.access.resolve_patient_scope`; the audit resource label comes from the URL name automatically.
- Caregiver signal facts never carry numbers (`coordination/README.md`). Template text carries no values and no dose.
- Glucose and lab values never go into log lines.
- Django tests: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test <label>` (Docker Desktop running). Never migrate or test against the dev database.
- After any change to `ALLOWED_OPERATIONS` or a documenting serializer, run `make api-schema` and commit the regenerated `frontend/lib/api/schema/django.json` and `frontend/lib/api/django.d.ts`. Every view with query parameters declares them with `extend_schema(operation_id=..., parameters=[OpenApiParameter(...)])`, as `DocumentListCreateView.get` does, or the typed client cannot send them.
- Frontend tests run in Vitest's node environment with no component-testing library; do not add one. Test pure helpers and the exported query/mutation option factories (driven through `QueryObserver` / `MutationObserver`, as `lib/queries/documents.test.ts` does). Components are checked in the browser.
- Commit messages carry no AI attribution (no `Co-Authored-By`, no "Generated with").

## Review Focus

- A French lab report giving `Glycémie 1,05 g/L` and `LDL 1,30 g/L` shows 105 and 130 mg/dL, not "skipped" (Task 5).
- Importing a month of CGM history with an old low does not page anyone; a low from two hours ago does (Task 7).
- A 30-day CGM window (about 8,600 readings) gives summary numbers over all of them and a chart with one point per day (Tasks 2-3).
- A CSV with a BOM, CRLF, `;` delimiter and `,` decimals imports; `03-04-2026` with nothing to disambiguate is refused, not guessed; the same file twice adds nothing; a wrong import can be undone in one action (Task 4).
- A caregiver or doctor calling any write endpoint gets 403 and nothing changes (Tasks 3-4).
- An old lab report uploaded after a newer one does not overwrite the profile (Task 6).

## File Structure

| File | Responsibility |
|---|---|
| `backend/django_app/monitoring/models.py` | add `GlucoseReading` |
| `backend/django_app/monitoring/glucose.py` | constants, `summarize`, `daily` (pure) |
| `backend/django_app/monitoring/glucose_csv.py` | `parse_glucose_csv` (pure) |
| `backend/django_app/monitoring/labs.py` | analyte table, `canonicalize`, `build_trends` |
| `backend/django_app/monitoring/sync.py` | `sync_profile` |
| `backend/django_app/monitoring/glucose_views.py` | glucose and lab-trend views, `single_patient` helper |
| `backend/django_app/monitoring/api_schemas.py` | documenting serializers |
| `backend/django_app/coordination/{models,policy,detectors,templates,tasks}.py`, `README.md` | two new kinds |
| `frontend/lib/glucose-api.ts`, `frontend/lib/queries/glucose.ts` | typed calls, option factories, hooks |
| `frontend/lib/glucose-format.ts` | unit conversion, chart shaping, error mapping (pure) |
| `frontend/components/monitoring/glucose-panel.tsx`, `lab-trends-card.tsx` | UI |

---

### Task 1: GlucoseReading model

**Files:**
- Create: `backend/django_app/monitoring/glucose.py`, `backend/django_app/monitoring/migrations/0011_glucosereading.py` (generated), `backend/django_app/monitoring/tests/test_glucose_model.py`
- Modify: `backend/django_app/monitoring/models.py`, `backend/django_app/monitoring/admin.py`

**Interfaces:**
- Produces: `GlucoseReading(patient, mg_dl, measured_at, context, source, note, import_batch, created_at)`; `GlucoseReading.Context` (`fasting, before_meal, after_meal, bedtime, other`, default `other`) and `GlucoseReading.Source` (`manual, csv`); `import_batch` is a nullable `UUIDField`; constants `MIN_MG_DL = 20`, `MAX_MG_DL = 600`, `TARGET_LOW = 70`, `TARGET_HIGH = 180`, `SEVERE_LOW = 54`, `VERY_HIGH = 250` in `monitoring/glucose.py`.

- [ ] **Step 1: Write failing tests** (users from `coordination.tests.factories`): `test_duplicate_reading_rejected` (same patient, `measured_at`, `mg_dl` twice raises `IntegrityError`); `test_range_validation` (`full_clean()` raises `ValidationError` for 19 and 601, passes for 20 and 600); `test_default_order_newest_first`.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_model`. Expected: FAIL (import error).
- [ ] **Step 3:** Add the constants module and the model: `PositiveSmallIntegerField` with Min/MaxValueValidator, `UniqueConstraint(fields=["patient","measured_at","mg_dl"], name="uniq_glucose_reading")`, `Index(fields=["patient","-measured_at"])`, `ordering = ["-measured_at"]`. Register it in admin like the other monitoring models. Run `manage.py makemigrations monitoring -n glucosereading`.
- [ ] **Step 4:** Run the label. Expected: PASS. Run `manage.py makemigrations --check --dry-run`. Expected: no changes.
- [ ] **Step 5: Commit** `feat(monitoring): add GlucoseReading model`.

### Task 2: Summary and daily numbers

**Files:**
- Modify: `backend/django_app/monitoring/glucose.py`
- Test: `backend/django_app/monitoring/tests/test_glucose_summary.py` (`SimpleTestCase`)

**Interfaces:**
- Produces: `summarize(values: Sequence[int]) -> dict` with keys `count, mean_mg_dl, cv_pct, pct_in_range, pct_below_70, pct_below_54, pct_above_180, pct_above_250, gmi`, all rounded to 1 decimal; empty input gives `count` 0 and `None` elsewhere; `cv_pct` uses the sample SD and is `None` for one reading; `gmi` is `None` when `count < 10`. `daily(readings: Iterable[tuple[datetime, int]]) -> list[dict]` with `{date: "YYYY-MM-DD", mean, min, max, count}` per local day (`timezone.localtime`), oldest first, `mean` rounded to 1 decimal.

- [ ] **Step 1: Write failing tests:** `[60,100,100,200,300]` gives `count 5, mean_mg_dl 152.0, cv_pct 64.2, pct_in_range 40.0, pct_below_70 20.0, pct_below_54 0.0, pct_above_180 40.0, pct_above_250 20.0, gmi None`; ten readings of 154 give `gmi 7.0`; `[]` gives `count 0`; `[54]` is not below 54; `[70]` and `[180]` are in range; `[250]` is not above 250. `daily`: readings at 2026-10-22 23:30 and 2026-10-23 00:30 Tunis time land on two dates; three readings 100, 150, 200 on one day give `{mean 150.0, min 100, max 200, count 3}`.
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
- Produces: `single_patient(request) -> tuple[int | None, Response | None]` (one patient id from the scope; 400 `{"detail": "patient_id is required"}` when the scope has more than one and none was given; an empty scope gives `(None, None)`); `GlucoseView` (`get`, `post`) at `glucose` (name `glucose`), `GlucoseDetailView` (`delete`) at `glucose/<int:pk>` (name `glucose-detail`); serializers `GlucoseReadingSerializer` (`id, mg_dl, measured_at, context, source, note`), `GlucoseSummarySerializer`, `GlucoseDaySerializer`, `GlucoseListResponseSerializer` (`items, total, summary, daily`), `GlucoseCreateSerializer`. Operations added to `ALLOWED_OPERATIONS` in this task: `GET /api/v1/glucose`, `POST /api/v1/glucose`, `DELETE /api/v1/glucose/{id}`.

- [ ] **Step 1: Write failing tests** (`APIClient.force_authenticate`; a verified doctor needs `DoctorProfile(user=doctor, is_verified=True)` plus `link_doctor`): patient POST `{"mg_dl": 110, "context": "fasting"}` is 201 and owned by the patient; doctor and caregiver POST are 403 and create nothing; `mg_dl` 19, 601, `"abc"` or missing, and `measured_at` 10 minutes ahead are 400; patient GET returns newest first with `summary.count` equal to the readings in the window; with 600 readings in the window `items` has 500 and `summary.count` is 600; `days=5` is 400 and `days=7` is 200; linked doctor GET with `patient_id` is 200 and adds one `audit.AuditEvent`; an unlinked doctor is 403; a doctor with two patients and no `patient_id` is 400; patient DELETE own row is 204; another patient's row id is 404 and the row stays; both responses pass `assert_conforms` against their serializers.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_api`. Expected: FAIL.
- [ ] **Step 3:** Implement. The patient-only guard follows `WellnessPlanGenerateView.post`. The window is `measured_at >= now - days`; fetch `values_list("measured_at", "mg_dl")` once for `summarize` and `daily`, and slice the queryset to 500 for `items`. Parse `measured_at` with `parse_datetime`; naive values become aware in the current timezone. Declare `patient_id` and `days` with `extend_schema`. Add the URL patterns and the three operations.
- [ ] **Step 4:** Run the label, then `make api-schema`. Expected: PASS and regenerated schema files.
- [ ] **Step 5: Commit** `feat(monitoring): glucose list, add and delete endpoints`.

### Task 4: CSV import and undo

**Files:**
- Create: `backend/django_app/monitoring/glucose_csv.py`, `backend/django_app/monitoring/tests/test_glucose_csv.py`, `backend/django_app/monitoring/tests/fixtures/libreview_patient.csv`, `dexcom_clarity.csv`
- Modify: `backend/django_app/monitoring/glucose_views.py`, `api_schemas.py`, `urls.py`, `backend/django_app/core/api_schema.py`, `test_glucose_api.py`, the regenerated schema files

**Interfaces:**
- Produces: `parse_glucose_csv(data: bytes, date_order: str | None = None) -> ParsedCsv`, where `ParsedCsv` is a dataclass `(rows: list[tuple[datetime, int]], rejected: int, errors: list[str])` with naive datetimes; exceptions `AmbiguousDateOrder`, `CsvUnreadable`, `CsvTooLarge` (subclasses of `ValueError` with safe messages). `GlucoseImportView` at `glucose/import` (multipart `file`, optional `date_order` of `dmy` or `mdy`) returns 200 `{batch, imported, skipped_duplicate, rejected, errors}` or 400 `{"detail": "ambiguous_date_order"}`, `{"detail": "file_too_large"}`, `{"detail": "unreadable_csv"}`. `GlucoseImportUndoView` at `glucose/import/<uuid:batch>` (delete, 204). Serializers `GlucoseImportRequestSerializer` (multipart, like `DocumentUploadSerializer`) and `GlucoseImportResultSerializer`. Operations added: `POST /api/v1/glucose/import`, `DELETE /api/v1/glucose/import/{batch}`.

- [ ] **Step 1:** Write the two fixture files from the headers the spec records: LibreView with one metadata line, then `Device,Serial Number,Device Timestamp,Record Type,Historic Glucose mg/dL,Scan Glucose mg/dL,...` (Record Type 0 rows fill Historic, 1 rows fill Scan); Clarity with `Index,Timestamp (YYYY-MM-DDThh:mm:ss),Event Type,...,Glucose Value (mg/dL)` and a few non-`EGV` rows plus one `Low` value. Put a comment at the top of the test module saying the layouts come from the University of Michigan example page, not vendor docs, and should be checked against a real export.
- [ ] **Step 2: Write failing tests** for `parse_glucose_csv`: both fixtures parse with the expected row counts (non-`EGV` rows skipped, `Low` rejected); ISO `2026-10-01T08:30:00` parses; a BOM, CRLF, `;` delimiter and a `5,6` value under a `mmol/L` header gives 101; `13-01-2026 08:00` resolves day-first; a file whose only dates are `03-04-2026 08:00` raises `AmbiguousDateOrder`, and with `date_order="dmy"` gives 3 April; `High`, blank, `15` and `700` count in `rejected` with at most 10 `errors`; no recognisable header raises `CsvUnreadable`; 60,001 data rows raises `CsvTooLarge`. View tests: a 3-row file gives `imported 3` and a `batch`; the same file again gives `imported 0, skipped_duplicate 3`; `DELETE glucose/import/<batch>` removes those 3 and leaves a manual reading; another patient's batch deletes nothing; a caregiver import is 403; a body over 10 MB is 400 `file_too_large`; both responses conform.
- [ ] **Step 3:** Run both labels. Expected: FAIL.
- [ ] **Step 4:** Implement with the `csv` module: decode `utf-8-sig`, falling back to `latin-1`; `csv.Sniffer().sniff(sample, delimiters=",;\t")`, falling back to `,`; header detection, glucose column choice and `EGV` filtering as the spec says; day/month order inferred from all dates in the file. In the view check `file.size` against `UPLOAD_MAX_MB` before reading, make times aware in the current timezone, and `bulk_create(..., ignore_conflicts=True, batch_size=1000)` with one new `uuid4` batch; `imported` is the row-count difference. Add the operations and regenerate the schemas.
- [ ] **Step 5:** Run the labels and `make api-schema`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(monitoring): glucose CSV import with undo`.

### Task 5: Lab normalisation and trends

**Files:**
- Create: `backend/django_app/monitoring/labs.py`, `backend/django_app/monitoring/tests/test_labs.py`
- Modify: `backend/django_app/monitoring/glucose_views.py` (`LabTrendsView`), `api_schemas.py`, `urls.py`, `backend/django_app/core/api_schema.py`, the regenerated schema files

**Interfaces:**
- Consumes: `single_patient` (Task 3).
- Produces: `canonicalize(test_name: str, numeric_value: float | None, unit: str | None) -> tuple[str, float] | None`; `build_trends(labs: Iterable[PatientLabResult]) -> dict` with `{"analytes": [{analyte, label, unit, series: [{observed_at, value, source_document_id}], latest, direction, target_status}], "skipped": int}`; `LabTrendsView` at `lab-trends` (name `lab-trends`); `LabTrendsResponseSerializer`. Operation added: `GET /api/v1/lab-trends`.
- Conversions to the canonical unit: HbA1c mmol/mol to % = 0.09148 x v + 2.152. Glucose: mmol/L x 18.016, g/L x 100. Creatinine: umol/L (also `µmol/L`) / 88.4, mg/L / 10. LDL, HDL, total cholesterol: mmol/L x 38.67, g/L x 100. Triglycerides: mmol/L x 88.57, g/L x 100. uACR: mg/mmol x 8.84. Plausible ranges after conversion: hba1c 3-20, glucose 20-800, creatinine 0.2-15, egfr 1-200, uacr 0-5000, ldl 10-500, hdl 5-150, total_cholesterol 50-600, triglycerides 20-3000. Targets: hba1c under 7.0, ldl under 100, triglycerides under 150, egfr 60 or above, uacr under 30, others `None`.

- [ ] **Step 1: Write failing tests** for `canonicalize` (`SimpleTestCase`): `("HbA1c", 48, "mmol/mol")` gives `("hba1c", ~6.54)`; `("Hémoglobine glyquée", 7.2, "%")` gives `("hba1c", 7.2)`; `("Glycémie à jeun", 1.05, "g/L")` gives `("glucose", 105.0)`; `("Glycémie", 5.5, "mmol/L")` gives `("glucose", ~99.1)`; `("Créatinine", 88.4, "µmol/L")` and `("Créatininémie", 10, "mg/L")` both give `("creatinine", ~1.0)`; `("LDL-C", 2.6, "mmol/L")` gives `("ldl", ~100.5)`; `("LDL cholestérol", 1.30, "g/L")` gives `("ldl", 130.0)`; `("HDL Cholesterol", 50, "mg/dL")` gives hdl; `("Cholestérol total", 5.0, "mmol/L")` gives total_cholesterol; `("Triglycérides", 1.5, "g/L")` gives `("triglycerides", 150.0)`; `("HbA1c", 7.1, None)` gives `("hba1c", 7.1)`; `None` for `("Creatinine", 1.0, None)`, `("HbA1c", 48, "%")`, `("Glucose urinaire", 0.5, "g/L")`, `("Vitamin D", 30, "ng/mL")` and a `None` value. `build_trends` (DB test): series oldest first; HbA1c 7.4 then 6.8 gives `direction "down"`, `target_status "within"`; 7.0 then 7.1 gives `flat`; one point gives `direction None`; a latest 7.0 gives `above`; an unconvertible row adds to `skipped`. View: patient GET 200 and conforms; a doctor with two patients and no `patient_id` is 400.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_labs`. Expected: FAIL.
- [ ] **Step 3:** Implement. Names: strip accents with `unicodedata`, lowercase, non-alphanumerics to spaces, then match aliases word-wise; check `ldl`, `hdl` and `total_cholesterol` before any generic cholesterol alias; a name containing `urine` or `urinaire` never maps to glucose. Units: compare lowercased with spaces removed and `µ` treated as `u`. Series date is `observed_at`, else `created_at`; keep the 60 most recent points; `flat` means a change under 2 percent between the last two points. Add the operation and regenerate schemas.
- [ ] **Step 4:** Run the label and `make api-schema`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): normalised lab trends endpoint`.

### Task 6: Profile sync

**Files:**
- Create: `backend/django_app/monitoring/sync.py`, `backend/django_app/monitoring/tests/test_sync.py`
- Modify: `backend/django_app/documents/services/pipeline.py` (end of `_persist_patient_lab_results`), `backend/django_app/monitoring/glucose_views.py`, `backend/django_app/documents/tests/test_pipeline_lab_results.py`

**Interfaces:**
- Consumes: `canonicalize` (Task 5).
- Produces: `sync_profile(patient_id: int) -> None`. It sets `PatientProfile.hba1c_level` to `Decimal(str(round(v, 2)))` of the newest plausible HbA1c lab by observation date, and `blood_glucose_level` to the newest `fasting` reading. It saves only changed fields and does nothing without a profile.

- [ ] **Step 1: Write failing tests:** an HbA1c of 8.1 dated 2026-01 created after a 7.0 dated 2026-06 leaves the profile at `Decimal("7.00")`; 48 mmol/mol sets `Decimal("6.54")`; a fasting reading of 105 sets `blood_glucose_level` to 105, and an `after_meal` 200 changes nothing; a patient without a profile does not raise. In `test_pipeline_lab_results.py`, persisting a lab report with `HbA1c 7.3 %` updates the profile.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_sync documents.tests.test_pipeline_lab_results`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. Call it at the end of `_persist_patient_lab_results` (it already runs inside the caller's `transaction.atomic`), and from the create and import views when a fasting reading was saved.
- [ ] **Step 4:** Run the same labels. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): keep profile HbA1c and fasting glucose current`.

### Task 7: Glucose alerts through coordination

**Files:**
- Create: `backend/django_app/coordination/migrations/0003_alter_coordinationsignal_kind.py` (generated)
- Modify: `backend/django_app/coordination/models.py`, `policy.py`, `detectors.py`, `templates.py`, `tasks.py`, `README.md`, `tests/test_policy.py`, `tests/test_detectors.py`, `tests/test_service.py`, `tests/test_tasks.py`; `backend/django_app/monitoring/glucose_views.py`, `backend/django_app/monitoring/tests/test_glucose_api.py`

**Interfaces:**
- Consumes: `GlucoseReading`, the constants in `monitoring/glucose.py`, `LOOKBACK_DAYS`.
- Produces: kinds `glucose_low` (urgent; facts: patient and doctor `{"mg_dl": lowest in that hour}`, caregiver `{"glucose": "very_low"}`) and `glucose_high` (notable; patient and doctor `{"readings_over_250": n, "pct_over_250": p}`); detectors `detect_glucose_low` and `detect_glucose_high` in `DETECTORS`; urgent title `"Urgent: very low glucose reading"`, placed after `crisis` in `URGENT_TITLES`. Views enqueue `coordination.tasks.evaluate_task` with `"event"` through `enqueue_after_commit`, at most once per request, when a saved reading is under 54 and measured in the last 24 hours.

- [ ] **Step 1: Write failing tests:**
  - Detectors: a 50 reading an hour ago gives one `glucose_low` keyed by its local date and hour, with the three role keys and no number in the caregiver facts. Readings of 50 and 45 in the same hour give one signal with `mg_dl` 45. A 54 gives none, and so does a 50 from 30 hours ago. With 20 readings in the window, three of 251, 260 and 300 give one `glucose_high` keyed by ISO week. Two such readings give none, and so do three readings of exactly 250. 3 over 250 among 288 readings (about 1 percent) give none.
  - `test_policy.py`: the urgent set includes `glucose_low`, and every `(kind, role)` in `AUDIENCES` has a `templates.TEXT` entry.
  - `test_service.py`: an event run for a patient with a recent 50 creates a `critical` patient `HealthAlert`, with compose patched to templates as in the existing tests.
  - `test_tasks.py`: `urgent_sweep` re-enqueues a patient with an unsent recent low.
  - Views (patch `coordination.tasks.evaluate_task.delay`, use `captureOnCommitCallbacks(execute=True)`): POST 50 enqueues once and POST 110 does not. An import with two recent lows enqueues once, and an import whose only low is 3 days old does not.
- [ ] **Step 2:** Run `manage.py test coordination monitoring.tests.test_glucose_api`. Expected: the new tests FAIL.
- [ ] **Step 3:** Add the `Kind` choices, `LEVELS`, `AUDIENCES`, `URGENT_TITLES`, templates, detectors, the enqueue calls and the sweep extension (patients with a reading under 54 in the last 24 hours whose hour key is not in `_sent_keys("glucose_low")`), plus the two `README.md` table rows. Template wording: the patient low line says to follow the care team's low blood sugar plan and to contact the care team; doctor and caregiver lines match the style of the existing ones; the high lines say readings have been running very high and are worth reviewing. No numbers and no dose anywhere. Run `manage.py makemigrations coordination`.
- [ ] **Step 4:** Run the same labels, then `manage.py test coordination monitoring`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(coordination): glucose low and high signals`.

### Task 8: Frontend data layer

**Files:**
- Create: `frontend/lib/glucose-api.ts`, `frontend/lib/queries/glucose.ts`, `frontend/lib/queries/glucose.test.ts`, `frontend/lib/glucose-format.ts`, `frontend/lib/glucose-format.test.ts`
- Modify: `frontend/lib/queries/keys.ts`

**Interfaces:**
- Consumes: the regenerated `components['schemas']` types and the seven operations.
- Produces:
  - `glucose-api.ts`: `listGlucose(patientId, days)`, `addGlucose(body)`, `deleteGlucose(id)`, `importGlucoseCsv(file, dateOrder?)` (multipart via `bodySerializer`, like `uploadDocument`), `undoGlucoseImport(batch)`, `getLabTrends(patientId)`.
  - `keys.ts`: `glucoseKeys.all(patientId)`, `glucoseKeys.list(patientId, days)`, `labTrendKeys.list(patientId)`.
  - `queries/glucose.ts`: option factories `glucoseListQueryOptions(patientId, days)`, `labTrendsQueryOptions(patientId)`, `addGlucoseOptions(client, patientId)`, `deleteGlucoseOptions(client, patientId)`, `importGlucoseOptions(client, patientId)`, `undoImportOptions(client, patientId)`, each mutation invalidating `glucoseKeys.all(patientId)` on success. Hooks wrap them: `useGlucose`, `useLabTrends`, `useAddGlucose`, `useDeleteGlucose`, `useImportGlucose`, `useUndoImport`. There is no polling.
  - `glucose-format.ts`: `type GlucoseUnit = 'mgdl' | 'mmol'`, `toDisplay(mgdl, unit)` (mmol to 1 decimal), `fromDisplay(value, unit)` (to an integer mg/dL), `loadUnit()` / `saveUnit(u)` (localStorage in try/catch, default `mgdl`), `toChartPoints(daily, unit)` (converts mean, min and max), `importErrorKind(err): 'ambiguous_date_order' | 'file_too_large' | 'unreadable_csv' | 'other'` (reads `detail` the way `lib/error-detail.ts` does).

- [ ] **Step 1: Write failing tests:**
  - Units: `toDisplay(180,'mmol')` is 10, `toDisplay(100,'mmol')` is 5.6, `fromDisplay(5.6,'mmol')` is 101, and `mgdl` is the identity both ways. `loadUnit()` returns `mgdl` when `localStorage` throws.
  - Chart: `toChartPoints` converts every field.
  - Errors: `importErrorKind` maps each detail string, and anything else to `other`.
  - Query options, following `documents.test.ts`: the keys contain the patient id and `days`. A successful `addGlucoseOptions` mutation invalidates the 7-day and 30-day lists for that patient and leaves another patient's untouched.
- [ ] **Step 2:** Run `cd frontend && pnpm exec vitest run lib/glucose-format.test.ts lib/queries/glucose.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the same command and `pnpm exec tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): glucose and lab trend data layer`.

### Task 9: Glucose panel

**Files:**
- Create: `frontend/components/monitoring/glucose-panel.tsx`
- Modify: `frontend/app/[locale]/dashboard/monitoring/page.tsx` (a "Glucose" tab using the page's `patientId`; `canWrite` is `user?.role === 'patient'`), `frontend/messages/en.json`, `fr.json`, `ar.json` (under `monitoring`)

**Interfaces:**
- Consumes: Task 8.
- Produces: `<GlucosePanel patientId={string} canWrite={boolean} />`.

- [ ] **Step 1:** Build the panel with these parts:
  - A 7/14/30-day switch.
  - Summary tiles. Labels say "of readings", and the GMI tile shows only when GMI is present, labelled as an estimate.
  - A recharts chart of `toChartPoints(daily)`: a mean line, a min-max area and a 70-180 reference band, with an `aria-label` that summarises it.
  - The latest readings list, with delete when `canWrite`.
  - An add form (value in the chosen unit, context, time defaulting to now). It sends `fromDisplay(...)` and `new Date(...).toISOString()`.
  - A CSV import. On `ambiguous_date_order` it shows a day-first / month-first choice and resubmits. After a success it shows the counts and an "Undo this import" button.
  - The unit toggle.
  - Loading, empty and error states.
  - Every string goes into all three message files.
- [ ] **Step 2:** Run `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit`. Expected: PASS.
- [ ] **Step 3:** Check it in the browser (`preview_start` for the frontend with the backend up). As a patient: add a reading, switch units, import the Task 4 fixtures, then undo one import. As a linked doctor: confirm the panel has no write controls. Note anything not checked for the PR description.
- [ ] **Step 4: Commit** `feat(frontend): glucose panel on the monitoring page`.

### Task 10: Lab trends card

**Files:**
- Create: `frontend/components/monitoring/lab-trends-card.tsx`
- Modify: `frontend/app/[locale]/dashboard/monitoring/page.tsx` (a "Lab trends" tab), `frontend/messages/en.json`, `fr.json`, `ar.json`

**Interfaces:**
- Consumes: `useLabTrends` (Task 8).
- Produces: `<LabTrendsCard patientId={string} />`.

- [ ] **Step 1:** Build one row per analyte: a small recharts line with an `aria-label`, the latest value and unit, a direction arrow with a text label, and the target status worded as "general target, ask your care team". Add a "N results could not be read" note when `skipped > 0`, plus loading, empty and error states. Every string goes into all three message files.
- [ ] **Step 2:** Run `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build`. Expected: PASS.
- [ ] **Step 3:** Check it in the browser with a patient who has uploaded a lab report, including one with French g/L values if one is available. Note what was not checked.
- [ ] **Step 4: Commit** `feat(frontend): lab trends on the monitoring page`.

### Task 11: Docs and full verification

**Files:**
- Modify: `AGENTS.md` (roadmap list: a D1 line linking the spec and plan), `docs/superpowers/specs/2026-10-23-diabetes-depth-design.md` (D1 marked as planned and linked; its D1 bullet still says the import is a Celery task, so correct it to synchronous)

- [ ] **Step 1:** Update the docs. Run `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_doc_paths.py -q`. Expected: PASS.
- [ ] **Step 2:** Run the full checks:
  - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test`
  - `cd backend && .venv/Scripts/python.exe -m ruff check .`
  - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
  - `make contract`
  - `make api-schema`, then `git status` must show no schema drift
  - the frontend command from Task 10

  Expected: all green. Summarise any failure instead of pasting raw pytest output.
- [ ] **Step 3: Commit** `docs: record D1 glucose log and lab trends`.
- [ ] **Step 4:** Push `diabetes-d1-glucose-labs` and open the PR. The description carries no AI attribution and lists what was and was not checked in the browser. Merge only after CI is green.
