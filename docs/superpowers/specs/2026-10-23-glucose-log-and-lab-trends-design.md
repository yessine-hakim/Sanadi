# D1: Glucose log and lab trends

Sub-project 1 of 3 in [the diabetes depth roadmap](2026-10-23-diabetes-depth-design.md). Written without a Q&A round (the owner said "go with your calls"), so every **[call]** is the author's choice and open to change. Live app or device connections are out of scope.

## Why

A patient has one `blood_glucose_level` and one `hba1c_level` on the profile and no history. Labs are OCR'd into `monitoring.PatientLabResult` but shown only as a per-document list, in whatever unit the report used. D1 gives glucose a time series with the standard summary numbers, turns labs into per-analyte trends in one unit, and raises alerts through the existing coordination pipeline. D2 (glycemic index) and D3 (lab ML) read this data.

## Goals

1. A patient records glucose readings (manual form, CSV import) and sees them with summary numbers.
2. Very low and sustained high readings alert the patient, the linked doctor and (for lows) caregivers, through `coordination`.
3. Labs show as trends per analyte, converted to one unit, with a plausibility check and a general target band.
4. A new HbA1c lab or fasting reading keeps the profile's `hba1c_level` / `blood_glucose_level` current, so fusion risk scoring uses fresh values.

## Non-goals and anti-goals

- No dosing, carb-ratio or insulin features. No diagnosis.
- No live app/device connections, no per-patient target bands, no FastAPI or ML work (D3). **[call]** Per-patient bands from the roadmap are deferred; the band is a constant, 70-180 mg/dL.
- Not true CGM time-in-range. Manual readings are sparse, so the metric is the **share of readings** in range, and the UI says "of readings". **[call]**
- Anti-goal: a wrong unit conversion or an unplausible value shown as fact. Conversions are table-driven and tested; a value outside the plausible range for its analyte is dropped from trends, not clamped.
- Dropped from the roadmap list **[call]**: ALT, TSH, B12 (not diabetes-core; add later as table rows).

## Design

### Data

`monitoring.GlucoseReading` (migration `0011`): `patient` FK, `mg_dl` (positive small int, validated 20-600), `measured_at`, `context` (`fasting`, `before_meal`, `after_meal`, `bedtime`, `other`; default `other`), `source` (`manual`, `csv`, `demo`), `note` (max 200, blank), `import_batch` (UUID, null for manual rows), `created_at`. Unique on (`patient`, `measured_at`, `mg_dl`) so re-importing a file adds nothing. Ordered by `-measured_at`. Values are stored in mg/dL. The display unit (mg/dL or mmol/L, divide by 18.016) is a per-viewer toggle kept in the browser, not a backend setting. **[call]**

### Summary numbers (`monitoring/glucose.py`, pure functions)

For a window of 7, 14 or 30 days, always over every reading in the window (not the capped list): `count`, `mean_mg_dl`, `cv_pct` (SD / mean), `pct_in_range` (70-180), `pct_below_70`, `pct_below_54`, `pct_above_180`, `pct_above_250`, and `gmi` (3.31 + 0.02392 x mean mg/dL) only when `count >= 10`, labelled an estimate. Empty window: all `null`, `count` 0.

### Endpoints (Django, `monitoring/urls.py`)

| Method and path | Who | Behaviour |
|---|---|---|
| `GET /api/v1/glucose?patient_id=&days=` | any role with access | Readings in the window (newest first, at most 500), the summary, and `daily` (`date`, `mean`, `min`, `max`, `count` per local day) for the chart, because a CGM import has about 288 readings a day and the 500-row list covers under two days of it. Goes through `resolve_patient_scope`, so doctor and caregiver reads are audited. If the scope has more than one patient and no `patient_id`, answer 400. `days` accepts 7, 14, 30, default 14. |
| `POST /api/v1/glucose` | the patient only | Body `mg_dl`, optional `measured_at` (default now; not more than 5 minutes in the future), `context`, `note`. 201 with the row. 403 for any other role. |
| `POST /api/v1/glucose/import` | the patient only | Multipart CSV, at most `settings.UPLOAD_MAX_MB` (10 MB) and 60,000 data rows (a 90-day Dexcom export at one reading every 5 minutes is about 26,000), read synchronously **[call: no Celery task; the file is bounded]**. Result `{batch, imported, skipped_duplicate, rejected, errors[]}` with at most 10 error strings. |
| `DELETE /api/v1/glucose/{id}` | the patient, own rows | 204. A typo needs an undo. |
| `DELETE /api/v1/glucose/import/{batch}` | the patient, own rows | 204; removes every reading from that import. A file imported with the wrong date order needs an undo. |
| `GET /api/v1/lab-trends?patient_id=` | any role with access | Per-analyte series, see below. Same scope rules as the glucose list. |

CSV parsing accepts the LibreView and Dexcom Clarity export shapes. The header row is the first row that has both a timestamp column (header contains `timestamp`) and a glucose column (header contains `glucose` and `mg/dl` or `mmol`); everything above it is skipped (LibreView puts one metadata line above the header in patient exports and two in provider exports). Known headers, from a University of Michigan help page with example exports (2025, not vendor documentation, so re-check against a real file): LibreView `Device Timestamp`, `Record Type`, `Historic Glucose mg/dL`, `Scan Glucose mg/dL` (mmol/L variants outside the US); Dexcom Clarity `Timestamp (YYYY-MM-DDThh:mm:ss)`, `Event Type`, `Glucose Value (mg/dL)`, where only `Event Type = EGV` rows are readings and values can be the words `High` or `Low`. When a row has more than one glucose column, the first non-empty one is used. A header containing `mmol` means convert. Rows with an unparseable time, a non-numeric value or a value outside 20-600 mg/dL are rejected and counted. Timestamps in `DD-MM-YYYY` or `MM-DD-YYYY` form are ambiguous: the parser infers the order if any date in the file has a first or second part above 12; otherwise it answers 400 `ambiguous_date_order` and the UI asks the patient to pick day-first or month-first and resubmits with `date_order`. Times without a zone are read in the server's configured timezone (`Africa/Tunis`) **[call]**.

### Alerts (existing `coordination` app)

Two new signal kinds, detected by `coordination/detectors.py` (DB-only like the others):

| Kind | Level | Rule | Key | Audiences |
|---|---|---|---|---|
| `glucose_low` | urgent | a reading under 54 mg/dL measured in the last 24 hours | local date and hour of the reading (`2026-10-23T14`), so a CGM low lasting an hour is one alert, not twelve | patient, doctor, caregiver |
| `glucose_high` | notable | in the lookback window, 3 or more readings over 250 mg/dL **and** more than 5 percent of all readings over 250 (the consensus ceiling for time above 250), so a CGM wearer is not flagged by a few spikes | ISO week, like `adherence_drop` | patient, doctor |

Only recent lows are urgent: importing a month of history must not page anyone about a low from three weeks ago. The doctor still sees old lows in the readings and summary.

Caregiver facts carry no number (a coordination rule): `glucose_low` tells caregivers only that a very low reading happened. Template wording (fixed text, no values): the low message tells the patient to follow their care team's low-blood-sugar plan and contact the care team, and gives no quantity or dose. After a manual reading under 54 is saved, or an import adds one measured in the last 24 hours, the view enqueues `coordination.evaluate` once with `enqueue_after_commit` so the alert is not left to the 5-minute sweep. The existing `urgent_sweep` is extended to cover `glucose_low` so a lost enqueue is recovered. New kinds need a `CoordinationSignal.Kind` migration, entries in `LEVELS`, `AUDIENCES`, `URGENT_TITLES` and `templates.TEXT`, and an update to `test_policy.py`, which asserts the exact urgent set.

### Labs (`monitoring/labs.py`)

A table of analytes: `hba1c` (%), `glucose` (mg/dL), `creatinine` (mg/dL), `egfr` (mL/min/1.73m2), `uacr` (mg/g), `ldl`, `hdl`, `total_cholesterol`, `triglycerides` (mg/dL). Each row has: accent-stripped English and French name aliases, the conversions from other units to the canonical unit, a plausible range (checked after conversion), and an optional general target (`hba1c` < 7.0 %, `ldl` < 100, `triglycerides` < 150, `egfr` >= 60, `uacr` < 30; none for glucose, HDL or creatinine because those depend on sex, fasting state or the lab). French reports (the server timezone is `Africa/Tunis`, and the OCR rules read French) usually give glucose, cholesterol and triglycerides in g/L and creatinine in mg/L, so those conversions are in the table: g/L x 100 to mg/dL, mg/L / 10 to mg/dL, alongside the mmol/L and umol/L ones. A row maps by `test_name` (not the stored `normalized_name`, which turns accented letters into spaces). A name mentioning urine (`urine`, `urinaire`) never maps to blood glucose; it can still map to `uacr`. A missing unit is accepted only for HbA1c (assumed %), because it is the one analyte where the unit is nearly always `%`; every other analyte with no unit is skipped. An unknown unit or an implausible converted value is skipped and counted in `skipped`.

`GET /lab-trends` returns, per analyte present: `analyte`, `unit`, `series` (`observed_at`, `value`, `source_document_id`, oldest first, capped at 60 points), `latest`, `direction` (`up`, `down`, `flat`, or `null` with fewer than 2 points; flat means a change under 2 percent between the last two points) and `target_status` (`within`, `above`, `below` or `null`), plus a top-level `skipped` count. Labs with no `numeric_value` are ignored. Date: `observed_at` or, if absent, `created_at`.

### Profile sync (`monitoring/sync.py`)

`sync_profile(patient_id)` sets `hba1c_level` to the newest plausible HbA1c lab (by observation date, not upload order, so an old report uploaded late cannot overwrite a newer value) and `blood_glucose_level` to the newest `fasting` reading, only when each differs from the current value. Called at the end of `_persist_patient_lab_results` and after a fasting reading is created or imported. Not done here **[call]**: re-triggering the fusion risk refresh; the next scheduled or manual refresh picks up the new values.

### Doctor dashboard

Sanadi is a demo and portfolio project, and the likely buyer is a clinic, so the doctor's first screen should show who needs attention. Each item in `DashboardOverviewView`'s `recent_patients` gains `glucose_pct_in_range` (share of readings in 70-180 over 14 days, `null` without readings) and `lows_7d` (count of readings under 54 in 7 days). The dashboard page shows them as "In range 72%" and a "2 lows this week" badge. The list still only holds patients who have a risk assessment (existing behaviour, not changed here). The overview is already recorded as a scope read in the audit log.

### Demo data

A demo opens on empty screens unless someone has logged a month of glucose. The new command `manage.py seed_demo_glucose` fills the synthetic patients that `generate_synthetic_datasets` creates (`patient.synthetic.*`; it stops with a clear message if they don't exist). It is deterministic (fixed random seed) and idempotent: it deletes the rows it made before (readings with `source = demo`, labs on its own `demo-lab-history` document) and writes them again with times relative to now, so it can be re-run before each demo. **[call]** Three profiles:

| Patient | Glucose (30 days) | Labs (12 months) | Shows |
|---|---|---|---|
| 1 | monitor-style, every 15 minutes, about 75 percent in range, one low under 54 last night | HbA1c steady near 6.8 % | GMI, daily chart, an urgent low alert |
| 2 | meter-style, 3-4 a day, often over 250 | HbA1c rising 7.9 to 9.2 % (one value in mmol/mol), LDL in g/L | a high alert, unit conversion |
| 3 | meter-style, improving over the month | HbA1c falling 9.1 to 7.4 %, eGFR and creatinine (umol/L), triglycerides in mmol/L | downward trends |

The synthetic command creates no `PatientProfile`, so the seed creates one if missing (type 2, nothing else filled) and ends by calling `sync_profile` for each patient. The recent low is picked up by the existing 5-minute `urgent_sweep`, so the demo alert appears without extra steps. Seeding is manual: one line in `deploy/README.md`, not part of the automatic deploy, because it writes demo accounts' health data **[call]**. The lab rows point at a document with no stored file, so their "view source" link does not open; acceptable for demo data.

### Order of work

CSV import is the heaviest piece and matters in a demo for one moment, so it is built last (backend, then UI) and can be dropped without touching anything else. Manual entry matters more: most people with type 2 diabetes use a finger-prick meter.

### Frontend

- `frontend/lib/glucose-api.ts` (typed client calls) and `frontend/lib/queries/glucose.ts` (hooks), keys `glucoseKeys.list(patientId, days)` and `labTrendKeys.list(patientId)` in `keys.ts`. Mutations invalidate the list for that patient. No polling (readings change only when someone adds one).
- `components/monitoring/glucose-panel.tsx`: summary tiles, a recharts chart of the daily mean with a min-max range and the 70-180 band, the add form and CSV import (patients only), delete on own rows, "undo this import" right after an import, the mg/dL / mmol/L toggle. The chart has a text alternative; the tiles carry the same numbers.
- `components/monitoring/lab-trends-card.tsx`: one small chart and a latest-value line per analyte, with the target status and the "skipped" note.
- Both mount as new tabs in the existing monitoring page, using that page's selected patient. Strings go in `messages/en.json`, `fr.json`, `ar.json` under `monitoring`.
- Every Django operation above is added to `ALLOWED_OPERATIONS` with serializers in `monitoring/api_schemas.py` and an `extend_schema` declaring its query parameters (as `DocumentListCreateView` does), then `make api-schema`.
- Tests: the frontend runs Vitest in a node environment with no component-testing library, and query tests drive the exported option factories through `QueryObserver` and `MutationObserver`. D1 keeps that: logic that can be wrong (unit conversion, chart data shaping, error-code handling) lives in pure functions with tests, and the components are checked in the browser. No new test dependency **[call]**.

### Access and audit

Reads use `resolve_patient_scope` (patient: own data; doctor: scope with audit; caregiver: accepted links with audit). Writes and deletes require `role == "patient"` and act only on `request.user`. No new relationship type, so no parity-matrix change. Glucose and lab values are patient health data: they must not appear in logs.

## Constraints from the repo

Django only (no FastAPI change); migrations via `makemigrations`, tests run against the throwaway `sanadi_contract` setup, never the dev database; new frontend loading uses TanStack hooks with the patient id in every key; commits carry no AI attribution; `make api-schema` output committed.

## Review focus

Unit mix-ups (mmol/L entered into a mg/dL field, `%` vs `mmol/mol`), readings timestamped in the future or far in the past, duplicate imports, a CSV with Windows line endings, BOM, semicolon delimiter or French decimal commas, a caregiver trying to write, a doctor listing without `patient_id`, an old lab report uploaded after a newer one.

## Open items (small, author's calls above)

Exact CSV column names get pinned from sample exports during implementation; target values are a general adult reference and are shown as "general target, ask your care team".
