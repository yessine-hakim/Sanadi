# Glucose Log and Lab Trends Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Patients log glucose readings and see summary numbers; labs show as per-analyte trends in one unit; very low and sustained high readings alert through coordination; the profile stays current.

**Architecture:** All Django (no FastAPI change). New model and pure-function modules in `monitoring`, new views in `monitoring/glucose_views.py`, two new coordination signal kinds, and two new tabs on the monitoring page that use TanStack hooks over the typed client.

**Tech Stack:** Django 5 + DRF + drf-spectacular, Celery (existing), Next.js 16, TanStack Query, recharts, next-intl, Vitest.

**Spec:** [docs/superpowers/specs/2026-10-23-glucose-log-and-lab-trends-design.md](../specs/2026-10-23-glucose-log-and-lab-trends-design.md)

## Global Constraints

- Glucose stored as integer mg/dL, valid 20-600. Target band constant 70-180. Severe low is under 54. High alert is 3 or more readings over 250 in the 7-day lookback.
- GMI = 3.31 + 0.02392 x mean mg/dL, only when `count >= 10`. mmol/L = mg/dL / 18.016.
- Writes (`POST`, `DELETE`) are patient-only and touch only `request.user`'s rows. Reads use `users.access.resolve_patient_scope`.
- Caregiver signal facts never carry numbers (see `coordination/README.md`). Template text carries no values and no dose.
- Run Django tests with `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test <label>` (Docker Desktop running). Never migrate or test against the dev database.
- After any change to `ALLOWED_OPERATIONS` or a documented serializer run `make api-schema` and commit the regenerated files under `frontend/lib/api/`.
- Commit messages carry no AI attribution (no `Co-Authored-By`, no "Generated with").
- New frontend data loading uses hooks in `frontend/lib/queries/`; every key includes the patient id; no hand-rolled fetch effects.

## Review Focus

- A CSV with a UTF-8 BOM, CRLF line endings, `;` delimiter and `,` decimals imports correctly (Task 4).
- A date like `03-04-2026` with no way to tell day-first from month-first is refused, not guessed (Task 4).
- A file imported twice adds nothing the second time (Task 4).
- An old lab report uploaded after a newer one does not overwrite the profile (Task 6).
- A caregiver or doctor calling a write endpoint gets 403 and nothing is written (Task 3).
- Creatinine with no unit, or HbA1c of 48 labelled `%`, is dropped from trends, not shown (Task 5).

## File Structure

| File | Responsibility |
|---|---|
| `backend/django_app/monitoring/models.py` | add `GlucoseReading` |
| `backend/django_app/monitoring/glucose.py` | constants and `summarize` (pure) |
| `backend/django_app/monitoring/glucose_csv.py` | `parse_glucose_csv` (pure) |
| `backend/django_app/monitoring/labs.py` | analyte table, `canonicalize`, `build_trends` (pure) |
| `backend/django_app/monitoring/sync.py` | `sync_profile` |
| `backend/django_app/monitoring/glucose_views.py` | the five views |
| `backend/django_app/monitoring/api_schemas.py` | documenting serializers |
| `backend/django_app/coordination/{detectors,policy,templates,tasks,models}.py` | new kinds |
| `frontend/lib/glucose-api.ts`, `lib/queries/glucose.ts` | typed calls and hooks |
| `frontend/lib/glucose-format.ts` | unit display helpers |
| `frontend/components/monitoring/{glucose-panel,lab-trends-card}.tsx` | UI |

---

### Task 1: GlucoseReading model

**Files:**
- Modify: `backend/django_app/monitoring/models.py`, `backend/django_app/monitoring/admin.py`
- Create: `backend/django_app/monitoring/migrations/0011_glucosereading.py` (generated), `backend/django_app/monitoring/tests/test_glucose_model.py`

**Interfaces:**
- Produces: `GlucoseReading(patient, mg_dl, measured_at, context, source, note, created_at)`; `GlucoseReading.Context` (`fasting, before_meal, after_meal, bedtime, other`) and `GlucoseReading.Source` (`manual, csv`) TextChoices; constants `MIN_MG_DL = 20`, `MAX_MG_DL = 600` in `monitoring/glucose.py`.

- [ ] **Step 1: Write failing tests** in `test_glucose_model.py` (use `coordination.tests.factories.make_patient`): `test_duplicate_reading_rejected` (same patient, `measured_at`, `mg_dl` twice raises `IntegrityError`); `test_range_validation` (`full_clean()` raises `ValidationError` for 19 and 601, passes for 20 and 600); `test_default_order_newest_first` (two rows, `list(GlucoseReading.objects.all())` has the later `measured_at` first).
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_model`. Expected: FAIL (import error).
- [ ] **Step 3:** Create `monitoring/glucose.py` holding only `MIN_MG_DL`, `MAX_MG_DL`, `TARGET_LOW = 70`, `TARGET_HIGH = 180`. Add the model with `PositiveSmallIntegerField` validated by Min/MaxValueValidator, `UniqueConstraint(fields=["patient","measured_at","mg_dl"], name="uniq_glucose_reading")`, `Index(fields=["patient","-measured_at"])`, `ordering = ["-measured_at"]`; register in admin like the other monitoring models. Run `manage.py makemigrations monitoring -n glucosereading`.
- [ ] **Step 4:** Run the test label again. Expected: PASS. Run `manage.py makemigrations --check --dry-run`. Expected: no changes.
- [ ] **Step 5: Commit** `feat(monitoring): add GlucoseReading model`.

### Task 2: Summary numbers

**Files:**
- Modify: `backend/django_app/monitoring/glucose.py`
- Test: `backend/django_app/monitoring/tests/test_glucose_summary.py` (`SimpleTestCase`)

**Interfaces:**
- Produces: `summarize(values: Sequence[int]) -> dict` with keys `count, mean_mg_dl, cv_pct, pct_in_range, pct_below_70, pct_below_54, pct_above_180, pct_above_250, gmi`. Percentages are shares of readings, rounded to 1 decimal. Empty input: `count` 0, all else `None`. `cv_pct` uses the sample standard deviation and is `None` for a single reading. `gmi` is `None` when `count < 10`.

- [ ] **Step 1: Write failing tests:** for `[60,100,100,200,300]` expect `count 5, mean_mg_dl 152.0, cv_pct 64.2, pct_in_range 40.0, pct_below_70 20.0, pct_below_54 0.0, pct_above_180 40.0, pct_above_250 20.0, gmi None`; for ten readings of `154` expect `gmi 7.0`; `[]` gives `count 0` and `None` elsewhere; `[54]` counts as not below 54 and `[70]`, `[180]` as in range; `[250]` is not above 250.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_summary`. Expected: FAIL.
- [ ] **Step 3:** Implement `summarize` with the `statistics` module; band edges inclusive at 70 and 180.
- [ ] **Step 4:** Run the label. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): glucose summary numbers`.

### Task 3: Glucose list, add and delete endpoints

**Files:**
- Create: `backend/django_app/monitoring/glucose_views.py`, `backend/django_app/monitoring/api_schemas.py`, `backend/django_app/monitoring/tests/test_glucose_api.py`
- Modify: `backend/django_app/monitoring/urls.py`, `backend/django_app/core/api_schema.py`, regenerated `frontend/lib/api/schema/django.json` and `frontend/lib/api/django.d.ts`

**Interfaces:**
- Consumes: `summarize` (Task 2), `GlucoseReading` (Task 1), `users.access.resolve_patient_scope`.
- Produces: views `GlucoseView` (`get`, `post`) and `GlucoseDetailView` (`delete`) at `glucose` and `glucose/<int:pk>`; helper `single_patient(request) -> tuple[int | None, Response | None]` (patient id from scope, 400 `{"detail": "patient_id is required"}` if the scope holds more than one and none was asked for); serializers `GlucoseReadingSerializer`, `GlucoseSummarySerializer`, `GlucoseListResponseSerializer` (`items`, `total`, `summary`), `GlucoseCreateSerializer`. Item shape: `{id, mg_dl, measured_at, context, source, note}`.

- [ ] **Step 1: Write failing tests** (`APIClient` with `force_authenticate`; users from `coordination.tests.factories`, a verified doctor needs `DoctorProfile(user=doctor, is_verified=True)`): patient POST `{"mg_dl": 110, "context": "fasting"}` is 201 and the row belongs to the patient; doctor and caregiver POST are 403 and create nothing; `mg_dl` 19, 601, `"abc"`, a missing `mg_dl`, and `measured_at` 10 minutes in the future are 400; patient GET returns the row newest first with a `summary` whose `count` matches; `days=5` is 400, `days=7` accepts; linked doctor GET with `patient_id` is 200 and writes one `audit.AuditEvent`; unlinked doctor with `patient_id` is 403; doctor linked to two patients with no `patient_id` is 400; patient DELETE own row is 204, another patient's row id is 404 and the row remains; `assert_conforms(self, GlucoseListResponseSerializer, response.json())` and the same for the create response.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_glucose_api`. Expected: FAIL.
- [ ] **Step 3:** Implement the views following `nutrition/views.py` (`WellnessPlanGenerateView` shows the patient-only guard) and `PatientLabResultsView` (scope handling); window filter on `measured_at >= now - days`, list capped at 500; parse `measured_at` with `django.utils.dateparse.parse_datetime`, naive values made aware in the current timezone. Add the five operations of Tasks 3-5 to `ALLOWED_OPERATIONS` only as each task lands (this task: `GET`/`POST /api/v1/glucose`, `DELETE /api/v1/glucose/{id}`). Add the URL patterns.
- [ ] **Step 4:** Run the label, then `make api-schema`. Expected: tests PASS, schema files change.
- [ ] **Step 5: Commit** `feat(monitoring): glucose list, add and delete endpoints`.

### Task 4: CSV import

**Files:**
- Create: `backend/django_app/monitoring/glucose_csv.py`, `backend/django_app/monitoring/tests/test_glucose_csv.py`, `backend/django_app/monitoring/tests/fixtures/` (small CSVs)
- Modify: `backend/django_app/monitoring/glucose_views.py`, `backend/django_app/monitoring/api_schemas.py`, `backend/django_app/monitoring/urls.py`, `backend/django_app/core/api_schema.py`, regenerated schema files; add test cases to `test_glucose_api.py`

**Interfaces:**
- Produces: `parse_glucose_csv(data: bytes, date_order: str | None = None) -> ParsedCsv` where `ParsedCsv` is a dataclass `(rows: list[tuple[naive datetime, int]], rejected: int, errors: list[str])`; raises `AmbiguousDateOrder` and `CsvTooLarge`/`CsvUnreadable` (all `ValueError` subclasses, safe messages). View `GlucoseImportView` at `glucose/import`: multipart `file`, optional `date_order` (`dmy` or `mdy`); 200 `{imported, skipped_duplicate, rejected, errors}`; 400 `{"detail": "ambiguous_date_order"}`; 400 for over 2 MB or over 20,000 rows. Serializer `GlucoseImportResultSerializer`.

- [ ] **Step 1:** Pin the real column names: look at one real LibreView export and one Dexcom Clarity export if the owner has them; otherwise record in a code comment that the headers below are from the vendors' public documentation and unverified. Header matching is case-insensitive: timestamp columns containing `timestamp` or `time`; glucose columns containing `glucose` and (`mg/dl` or `mmol`); metadata lines above the header row are skipped by taking the first row that has both. LibreView rows use either `Historic Glucose` or `Scan Glucose`; Clarity rows count only when `Event Type` is `EGV` if that column exists.
- [ ] **Step 2: Write failing tests** for `parse_glucose_csv` with small inline byte strings: ISO timestamps `2026-10-01T08:30:00,110` parse; a BOM, CRLF, `;` delimiter and `5,6` decimal comma with a `mmol/L` header gives `101` (5.6 x 18.016, rounded); `13-01-2026 08:00` forces day-first; `03-04-2026 08:00` alone raises `AmbiguousDateOrder`, and with `date_order="dmy"` parses to 3 April; value `High`, a blank value, `15` and `700` are counted in `rejected` and add at most 10 `errors`; no recognisable header raises `CsvUnreadable`. View tests: import a 3-row file gives `imported 3`; the same file again gives `imported 0, skipped_duplicate 3`; caregiver gets 403; a 2.1 MB body is 400; a row under 54 imported within the lookback window enqueues coordination once (patch `coordination.tasks.evaluate_task.delay`, `captureOnCommitCallbacks(execute=True)`).
- [ ] **Step 3:** Run both test labels. Expected: FAIL.
- [ ] **Step 4:** Implement with the `csv` module (`csv.Sniffer` limited to `,;\t`, falling back to `,`), decode `utf-8-sig` then `latin-1`. Naive times are made aware with the current timezone. In the view use `bulk_create(..., ignore_conflicts=True)`; `imported` is the row-count difference, `skipped_duplicate = len(rows) - imported`. Add the `POST /api/v1/glucose/import` operation and regenerate schemas.
- [ ] **Step 5:** Run the labs and `make api-schema`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(monitoring): glucose CSV import`.

### Task 5: Lab normalisation and trends

**Files:**
- Create: `backend/django_app/monitoring/labs.py`, `backend/django_app/monitoring/tests/test_labs.py`
- Modify: `backend/django_app/monitoring/glucose_views.py` (add `LabTrendsView`), `backend/django_app/monitoring/api_schemas.py`, `backend/django_app/monitoring/urls.py`, `backend/django_app/core/api_schema.py`, regenerated schema files

**Interfaces:**
- Produces: `canonicalize(test_name: str, numeric_value: float | None, unit: str | None) -> tuple[str, float] | None` (analyte key, value in canonical unit); `build_trends(labs: Iterable[PatientLabResult]) -> dict` returning `{"analytes": [{analyte, label, unit, series: [{observed_at, value, source_document_id}], latest, direction, target_status}], "skipped": int}`; `LabTrendsView` at `lab-trends`; serializer `LabTrendsResponseSerializer`. Conversions: HbA1c mmol/mol to % = 0.09148 x v + 2.152; glucose mmol/L x 18.016; creatinine umol/L / 88.4; cholesterol (LDL, HDL, total) mmol/L x 38.67; triglycerides mmol/L x 88.57; uACR mg/mmol x 8.84. Plausible ranges after conversion: hba1c 3-20, glucose 20-800, creatinine 0.2-15, egfr 1-200, uacr 0-5000, ldl 10-500, hdl 5-150, total_cholesterol 50-600, triglycerides 20-3000.

- [ ] **Step 1: Write failing tests** (`SimpleTestCase` for `canonicalize`): `("HbA1c", 48, "mmol/mol")` is `("hba1c", ~6.54)`; `("Hémoglobine glyquée", 7.2, "%")` is `("hba1c", 7.2)`; `("Glycémie", 5.5, "mmol/L")` is `("glucose", ~99.1)`; `("Créatinine", 88.4, "µmol/L")` is `("creatinine", ~1.0)`; `("LDL-C", 2.6, "mmol/L")` is `("ldl", ~100.5)`; `("HDL Cholesterol", 50, "mg/dL")` is hdl; `("Cholestérol total", 5.0, "mmol/L")` is total_cholesterol (not ldl or hdl); `("HbA1c", 7.1, None)` is `("hba1c", 7.1)`; `("Creatinine", 1.0, None)`, `("HbA1c", 48, "%")`, `("Vitamin D", 30, "ng/mL")` and a `None` value are all `None`. `build_trends` (DB test, labs created for one patient): series oldest first; HbA1c 7.4 then 6.8 gives `direction "down"`, `target_status "within"`; 7.0 then 7.1 gives `"flat"`; one point gives `direction None`; latest 7.0 gives `target_status "above"` (target is under 7.0); an unconvertible row raises `skipped`. View tests: patient GET 200 and conforms to the serializer; doctor with two patients and no `patient_id` is 400.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_labs`. Expected: FAIL.
- [ ] **Step 3:** Implement. Name matching strips accents (`unicodedata`) and lowercases, then checks aliases word-wise; check `ldl`, `hdl` and `total_cholesterol` before any generic cholesterol alias. Series date is `observed_at` else `created_at`; cap 60 most recent points; `flat` means a change under 2 percent between the last two points. Targets: hba1c under 7.0, ldl under 100, triglycerides under 150, egfr 60 or above, uacr under 30; others `None`. Add the `GET /api/v1/lab-trends` operation and regenerate schemas.
- [ ] **Step 4:** Run the label and `make api-schema`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): normalised lab trends endpoint`.

### Task 6: Profile sync

**Files:**
- Create: `backend/django_app/monitoring/sync.py`, `backend/django_app/monitoring/tests/test_sync.py`
- Modify: `backend/django_app/documents/services/pipeline.py` (end of `_persist_patient_lab_results`), `backend/django_app/monitoring/glucose_views.py` (after a fasting reading is created or imported), `backend/django_app/documents/tests/test_pipeline_lab_results.py`

**Interfaces:**
- Consumes: `canonicalize` (Task 5).
- Produces: `sync_profile(patient_id: int) -> None`. Sets `PatientProfile.hba1c_level` to the newest plausible HbA1c lab (by observation date) and `blood_glucose_level` to the newest `fasting` reading; saves only changed fields; does nothing if the patient has no profile.

- [ ] **Step 1: Write failing tests:** HbA1c labs 8.1 (dated 2026-01) created after 7.0 (dated 2026-06) leave the profile at `7.0`; an HbA1c of 48 `mmol/mol` sets `6.54`; a fasting reading of 105 sets `blood_glucose_level` 105 while an `after_meal` 200 changes nothing; a patient without a profile does not raise. In `test_pipeline_lab_results.py` add a case: persisting a lab report with HbA1c `7.3 %` updates the profile.
- [ ] **Step 2:** Run `manage.py test monitoring.tests.test_sync documents.tests.test_pipeline_lab_results`. Expected: new tests FAIL.
- [ ] **Step 3:** Implement `sync_profile`; call it at the end of `_persist_patient_lab_results` (after the loop, only on the path that wrote labs) and from the create and import views when a fasting reading was saved.
- [ ] **Step 4:** Run the same labs. Expected: PASS.
- [ ] **Step 5: Commit** `feat(monitoring): keep profile HbA1c and fasting glucose current`.

### Task 7: Glucose alerts through coordination

**Files:**
- Modify: `backend/django_app/coordination/models.py`, `policy.py`, `detectors.py`, `templates.py`, `tasks.py`, `README.md`, `tests/test_policy.py`, `tests/test_detectors.py`, `tests/test_tasks.py`, `tests/test_service.py`; `backend/django_app/monitoring/glucose_views.py`
- Create: `backend/django_app/coordination/migrations/0003_alter_coordinationsignal_kind.py` (generated)

**Interfaces:**
- Consumes: `GlucoseReading`, `LOOKBACK_DAYS`.
- Produces: kinds `glucose_low` (urgent; audiences patient, doctor, caregiver; facts: patient `{"mg_dl": n}`, doctor `{"mg_dl": n}`, caregiver `{"glucose": "very_low"}`; key `str(reading.id)`) and `glucose_high` (notable; audiences patient, doctor; facts `{"readings_over_250": n}`; key ISO date of the latest such reading); detectors `detect_glucose_low`, `detect_glucose_high`; urgent title `"Urgent: very low glucose reading"`. Views enqueue `evaluate_task` with `"event"` through `enqueue_after_commit` when a manual reading under 54 is saved (import: once if any imported row under 54 falls in the lookback).

- [ ] **Step 1: Write failing tests:** detector tests like the existing lab one: a 50 reading gives one `glucose_low` with the three role keys and the caregiver facts holding no number; 54 gives none; a reading older than the lookback gives none; three readings of 251, 260, 300 give one `glucose_high`, two give none, readings of exactly 250 do not count. In `test_policy.py` update the urgent set to include `glucose_low`, and add a test that every `(kind, role)` in `AUDIENCES` has a `templates.TEXT` entry. `test_service.py`: an event run for a patient with a 50 reading creates a `critical` `HealthAlert` for the patient (compose patched to templates, as the existing tests do). `test_tasks.py`: `urgent_sweep` re-enqueues a patient with an unsent `glucose_low` reading. View: POST 50 enqueues once (patch `coordination.tasks.evaluate_task.delay`, use `captureOnCommitCallbacks(execute=True)`), POST 110 does not.
- [ ] **Step 2:** Run `manage.py test coordination monitoring.tests.test_glucose_api`. Expected: new tests FAIL.
- [ ] **Step 3:** Add the `Kind` choices, `LEVELS`, `AUDIENCES`, `URGENT_TITLES` (after `crisis`), templates (patient low: tells the patient to follow their care team's low blood sugar plan and contact the care team; doctor and caregiver lines in the style of the existing ones; high: patient and doctor lines; no numbers, no dose), the two detectors in `DETECTORS`, the `urgent_sweep` extension (unsent `glucose_low` reading ids within the lookback, via `_sent_keys("glucose_low")`), and the README table rows. Run `manage.py makemigrations coordination`.
- [ ] **Step 4:** Run the same labs, then the full `manage.py test coordination monitoring`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(coordination): glucose low and high signals`.

### Task 8: Frontend data layer

**Files:**
- Create: `frontend/lib/glucose-api.ts`, `frontend/lib/queries/glucose.ts`, `frontend/lib/queries/glucose.test.ts`, `frontend/lib/glucose-format.ts`, `frontend/lib/glucose-format.test.ts`
- Modify: `frontend/lib/queries/keys.ts`

**Interfaces:**
- Consumes: the regenerated `components['schemas']` types and the five operations.
- Produces: `listGlucose(patientId, days)`, `addGlucose(body)`, `deleteGlucose(id)`, `importGlucoseCsv(file, dateOrder?)`, `getLabTrends(patientId)` in `glucose-api.ts`; keys `glucoseKeys.list(patientId, days)` and `labTrendKeys.list(patientId)`; hooks `useGlucose(patientId, days)`, `useAddGlucose(patientId)`, `useDeleteGlucose(patientId)`, `useImportGlucose(patientId)`, `useLabTrends(patientId)` (mutations invalidate `glucoseKeys` for that patient and, for glucose, nothing else); `glucose-format.ts`: `type GlucoseUnit = 'mgdl' | 'mmol'`, `toDisplay(mgdl: number, unit: GlucoseUnit): number` (mmol rounded to 1 decimal), `fromDisplay(value: number, unit: GlucoseUnit): number`, `loadUnit(): GlucoseUnit` and `saveUnit(u)` using `localStorage` inside try/catch with `mgdl` as the fallback.

- [ ] **Step 1: Write failing tests:** `toDisplay(180, 'mmol')` is `10`, `toDisplay(100, 'mmol')` is `5.6`, `fromDisplay(5.6,'mmol')` is `101`, `mgdl` is the identity; `loadUnit()` returns `mgdl` when `localStorage` throws. Query tests follow `lib/queries/documents.test.ts`: keys include the patient id; `useAddGlucose` success invalidates the list.
- [ ] **Step 2:** Run `cd frontend && pnpm exec vitest run lib/glucose-format.test.ts lib/queries/glucose.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement. The multipart import call mirrors `uploadDocument` in `lib/documents-api.ts`.
- [ ] **Step 4:** Run the same command plus `pnpm exec tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): glucose and lab trend data layer`.

### Task 9: Glucose and lab trend UI

**Files:**
- Create: `frontend/components/monitoring/glucose-panel.tsx`, `frontend/components/monitoring/lab-trends-card.tsx`
- Modify: `frontend/app/[locale]/dashboard/monitoring/page.tsx` (two tabs, using the page's selected patient), `frontend/messages/en.json`, `fr.json`, `ar.json` (under `monitoring`)

**Interfaces:**
- Consumes: Task 8 hooks and `glucose-format.ts`; the current user's role from the existing auth context decides whether the add form, import and delete controls show (patients only).
- Produces: `<GlucosePanel patientId canWrite />` and `<LabTrendsCard patientId />`.

- [ ] **Step 1:** Build `GlucosePanel`: window switch (7/14/30), summary tiles (labels say "of readings"; GMI tile only when present, labelled estimate), a recharts line chart with the 70-180 band, readings list with delete, add form (value, context, time), CSV import button, unit toggle; on `ambiguous_date_order` show a day-first / month-first choice and retry with `date_order`. Build `LabTrendsCard`: per analyte a small chart, latest value, direction, target status shown as "general target, ask your care team", and the `skipped` note. Empty and error states for both. Add every string to all three message files.
- [ ] **Step 2:** Add a small render test for each component with mocked hooks (follow an existing component test if present; otherwise Vitest with the repo's testing setup): the add form is absent when `canWrite` is false; the mmol toggle changes a displayed 180 to 10.0; the skipped note shows when `skipped > 0`.
- [ ] **Step 3:** Run `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build`. Expected: all pass.
- [ ] **Step 4:** Check in the browser (`preview_start` for the frontend with the backend running): add a reading, import a small CSV, switch unit, open as a patient and as a linked doctor. Record what was and was not checked in the PR description.
- [ ] **Step 5: Commit** `feat(frontend): glucose panel and lab trends on the monitoring page`.

### Task 10: Docs and full verification

**Files:**
- Modify: `AGENTS.md` (roadmap list: add D1 line and link both docs), `docs/superpowers/specs/2026-10-23-diabetes-depth-design.md` (mark D1 as planned with a link)

- [ ] **Step 1:** Update the docs. Run `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_doc_paths.py -q`. Expected: PASS.
- [ ] **Step 2:** Run the full checks: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test`; `cd backend && .venv/Scripts/python.exe -m ruff check .`; `cd backend/django_app && python manage.py makemigrations --check --dry-run`; `make contract`; `make api-schema` then `git status` shows no uncommitted schema drift; the frontend command from Task 9. Expected: all green. If anything fails, fix it before moving on and summarise failures without pasting raw pytest output.
- [ ] **Step 3: Commit** `docs: record D1 glucose log and lab trends`.
- [ ] **Step 4:** Open the PR from `diabetes-d1-glucose-labs`; description carries no AI attribution; merge only after CI is green.
