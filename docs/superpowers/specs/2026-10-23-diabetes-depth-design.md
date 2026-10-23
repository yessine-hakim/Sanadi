# Diabetes depth: glucose log, labs, glycemic index, lab ML

Status: draft roadmap, not yet approved. Written without a Q&A round (the owner said "proceed"), so every choice below is the author's call until the owner confirms it. Calls are marked **[call]**.

## Why

Sanadi is a diabetes platform, but the diabetes-specific data is thin. A patient has one `blood_glucose_level` and one `hba1c_level` on their profile and nothing over time. Labs are OCR'd and stored but only displayed. Meals carry a qualitative GI label from the LLM. The risk model reads nine profile fields. The goal is to make the data, the food guidance and the risk model carry real diabetes signal.

## What exists today (checked in the code)

| Area | State |
|---|---|
| Glucose | Single values on `users_patientprofile` (`blood_glucose_level`, `hba1c_level`). No readings table, no time series. |
| Labs | `monitoring.PatientLabResult` (name, `normalized_name`, `numeric_value`, unit, reference range, `is_out_of_range`, `observed_at`), filled from OCR by the documents pipeline. HbA1c has extraction rules. No trends, no unit conversion, no use by any model. |
| Glycemic index | `weekly_wellness_pipeline.py` asks the LLM for `glycemic_index: low\|medium\|high` and `glycemic_load: low\|medium\|high` per meal. No numbers, no food table. Meal-photo analysis returns macros only. |
| ML | Fusion v11: a LightGBM on nine profile fields (age, BMI, HbA1c, glucose, hypertension, heart disease, gender, smoking) plus image scores (DR, thermal foot, tongue). Loaded from `clinic/models/tabular/`. |

## Goals

1. Glucose over time, with the standard measures (time in range, average, variability) and alerts into the existing `HealthAlert` flow.
2. Labs as a structured, trended record, not only a list of OCR rows.
3. Numeric glycemic index and glycemic load for foods, shown on meal photos and used by the wellness planner as a daily budget.
4. ML on labs that feeds the existing risk fusion, with honest limits.

## Non-goals and anti-goals

- No insulin dosing advice or dose calculators. Anything that tells a patient how much medication to take is out.
- No diagnosis. Outputs are "worth discussing with your doctor", and the doctor sees them first for anything above low.
- No new LLM or provider path outside `core/llm.py`. No Hugging Face API. No runtime weight downloads.
- Not a clinical device. The demo model is trained on public data and labelled as a demo (see `sanadi-project-goal`: demo/portfolio project).
- Anti-goal: a model that looks accurate on synthetic data and means nothing. No training on `generate_synthetic_datasets` output alone.

## Order of work **[call]**

Three sub-projects, each its own spec then plan (per `AGENTS.md`). The order is by dependency: D1 gives D2 and D3 their data.

### D1: Glucose log and lab trends

Status: implemented on branch `diabetes-d1-glucose-labs`. Spec: [glucose-log-and-lab-trends-design](2026-10-23-glucose-log-and-lab-trends-design.md); plan: [glucose-log-and-lab-trends](../plans/2026-10-23-glucose-log-and-lab-trends.md). The bullets below are the original roadmap text; where the spec differs, the spec wins.

- **Django** (`monitoring` app): new `GlucoseReading` (patient, `mg_dl`, `measured_at`, `context`: fasting / before meal / after meal / bedtime / other, `source`: manual / csv, optional `note`). Store mg/dL; display mmol/L by user preference.
- **Entry**: manual form plus CSV import (LibreView and Dexcom Clarity exports) **[call]**. The import runs synchronously in the request (bounded to 10 MB and 60,000 rows, so no Celery task), idempotent on (patient, `measured_at`, `mg_dl`), with undo of the last import. Live app and device connections were dropped (owner's call, 2026-10-23), along with the web research on which vendors allow them.
- **Metrics** (computed in Django, pure functions, tested): time in range 70-180 mg/dL, time below 70, time above 250, mean, GMI, coefficient of variation, per 7/14/30 days. The 70-180 band is the common consensus target; make the band a per-patient setting that a doctor can change.
- **Alerts**: a low or a sustained-high reading raises an alert through `coordination` (patient, doctor, and caregivers for lows). Severe low (<54) is `urgent`.
- **Labs**: normalise `PatientLabResult` to a canonical analyte list (HbA1c, fasting glucose, creatinine, eGFR, urine albumin/creatinine ratio, LDL, HDL, triglycerides, total cholesterol, ALT, TSH, B12). Add unit conversion (HbA1c % to mmol/mol, glucose mg/dL to mmol/L, cholesterol and creatinine pairs) and ADA-style target ranges kept in one table in code. Per-analyte trend endpoint (series, last value, direction, out-of-range flag).
- **Profile sync**: when a new HbA1c lab or fasting reading arrives, update `hba1c_level` / `blood_glucose_level` on the profile so the existing fusion keeps working. Check first what the documents pipeline already does here.
- **Frontend**: glucose log screen and a labs trend screen under `dashboard/monitoring` using `frontend/lib/queries/` hooks and the typed API modules. Add each Django endpoint to `ALLOWED_OPERATIONS` and run `make api-schema`.
- **Doctor dashboard**: each `recent_patients` item in the overview gains `glucose_pct_in_range` and `lows_7d`, shown on the dashboard.
- **Demo seed**: the manual command `python manage.py seed_demo_glucose` (after `generate_synthetic_datasets`) gives the synthetic demo patients a glucose history.
- **Access and audit**: every endpoint goes through `users/access.py`, so doctor and caregiver reads are audited. Add parity-matrix rows only if a new relationship type appears (none expected).

### D2: Glycemic index and load

- **Food table** in Postgres, owned by a Django app (`nutrition`): `FoodGI` (name, aliases, `gi`, `serving_g`, `carb_g_per_serving`, `source`, `confidence`). GL = GI x available carbs (g) / 100.
- **Data source [call, needs owner]**: a curated table seeded from published GI values. The University of Sydney GI database is the usual reference, but its redistribution terms must be checked before bundling. Fallback is a small hand-curated seed (a few hundred foods, including Mediterranean and North African staples such as dates, couscous, khobz, chickpeas, harissa dishes **[guess: the OCR rules handle French lab reports, so the likely users eat these]**), each with a citation.
- **Matching**: food name to `FoodGI` row using the `sanadi-embedding` alias and a `vector(1536)` column (no index, exact scan, per the pgvector rules), written and read with literal SQL in `core/db.py`. Below a similarity threshold, return "GI unknown" or an LLM estimate flagged `estimated`. Never show an estimate as a measured value.
- **Where it shows up**: (a) meal-photo analysis returns per-item GI and meal GL; (b) the wellness planner prompt receives real GI/GL values and the daily GL budget, and the output schema's `glycemic_index` / `glycemic_load` become numbers with a band (low <=55, medium 56-69, high >=70; GL low <=10, high >=20); (c) the nutrition screen shows a daily GL bar.
- **Personal response (stretch, not v1)**: compare the patient's post-meal reading (from D1) with the predicted GL, to show "this food hits you harder than average".

### D3: Lab ML

Be explicit that this is the weakest-grounded part. Order inside D3 matters:

1. **Rules first, no ML (ships with D1).** Out-of-range flags and trends already catch most of the value. ML must beat this to justify itself.
2. **HbA1c forecast [call]**: predict the next HbA1c (about 3 months) from the HbA1c history, glucose-log metrics, and recent meal GL. Small model (ridge or gradient boosting) with prediction intervals. Needs real longitudinal data; with none, ship a transparent linear trend and label it as a trend, not a model.
3. **Complication-risk model [call]**: kidney and cardiovascular risk from labs (eGFR, uACR, creatinine, LDL, triglycerides, HbA1c, BP, age). Train on NHANES (public, has these labs and diabetes status). Treat it as one more modality in the fusion: new feature columns mean retraining the tabular model and updating `tabular_feature_columns.json`, so ship it as a separate predictor first and fuse it behind a flag. Missing labs must lower confidence (the fusion already has confidence factors), not default to zero.
4. **Packaging**: weights in gitignored `models/` folders, loaded from local files, CPU-only, inference in plain `def` routes. Training code and the exact dataset version live in a script under `backend/fastapi_ai/scripts/` so a result can be reproduced. A model card (data, metrics, known failure cases) sits beside the weights.
5. **Evaluation gate**: report AUROC and calibration on a held-out NHANES split, and subgroup results by age and sex. The UI states "demo model trained on population survey data" next to every score.

## Constraints from the repo

- All ML in FastAPI; Django never imports model code. Django calls FastAPI with `X-Internal-Key`; FastAPI reads Django-owned tables with literal SQL (`test_sql_schema_contract.py` checks it; `DYNAMIC_SQL` stays empty).
- One DB pool (`core/db.py`). No `override=True` in env loading. Do not add uvicorn workers.
- Migrations are Django's; run `makemigrations --check`. Never migrate or test against the dev DB; use `sanadi_contract`.
- New frontend data loading uses the TanStack hooks, with query keys that include the patient id.
- Dependencies via `uv add --package <name>` in `backend/`, lock committed (scikit-learn or LightGBM are likely already present; check before adding).
- No AI attribution in commits or PRs.

## Risks

- **Clinical safety**: wrong or misread values on a diabetes screen cause harm. Mitigation: unit conversion tests, explicit "estimated" labels, no dosing, doctor-first alerts.
- **Data**: no real longitudinal patient data, so D3 claims stay modest.
- **Licensing**: GI database terms (D2) and NHANES terms of use (D3, public domain US data, but cite it).
- **Scope**: three sub-projects. D1 alone is a full phase; do not merge them.

## Open questions for the owner

1. Glucose entry: manual + CSV is the plan; live app connections are deferred.
2. GI source: are you fine with a small hand-curated, cited table, or do you have the licensed Sydney database?
3. Is a demo-grade NHANES model acceptable for D3, or should it wait until real data exists?
4. Unit preference: mg/dL only, or per-user mg/dL / mmol/L? (Author's call: store mg/dL, display per user.)

## Next step

On approval: write the D1 spec and plan (`docs/superpowers/specs/` and `plans/`), on a branch, and execute it before starting D2.
