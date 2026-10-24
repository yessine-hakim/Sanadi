# ADA glycemic category as the risk headline

Date: 2026-10-24. Status: draft for review.

## Why

The "Current Risk Assessment" card shows a Low/High/Critical tier and a "diabetes probability" that comes from a LightGBM model trained on a two-label Kaggle dataset. A sweep of the real model (2026-10-24) showed it does not follow the ADA *Standards of Care in Diabetes—2026*, Section 2 (Diabetes Care 49 Suppl 1:S27-S49, doi:10.2337/dc26-S002):

- Glucose 100-125 shows 15%, but 126-199 shows 0%: a diabetes-range reading looks safer than a prediabetes one. The code keeps the raw model score for diabetes-range inputs, and the model scores them near zero.
- HbA1c 6.4 gives about 97% and HbA1c 6.5 (the diagnostic cut-off) gives about 1%.
- Age 21 to 75, BMI 17 to 40, hypertension, heart disease and smoking move the score by under 3 points, although ADA treats them as the screening risk factors.
- The profile glucose has no context (fasting, 2-hour or random), but every ADA cut-off depends on it.
- The tongue image model can lift a 0% result to 20% on a signal ADA does not recognise.
- The advice ("Low risk, annual screening") does not match ADA: repeat an above-cut-off result, retest prediabetes yearly, repeat a normal result at least every 3 years.

The patient-facing headline becomes the ADA category, decided by deterministic rules. The model percentage stops being shown and stops deciding anything.

## Goals

1. The headline is one of five categories: **Insufficient data**, **Normal**, **Prediabetes**, **Diabetes range, needs confirmation**, **Diabetes (confirmed by two results)**.
2. The risk screen has two cards: an **ADA card** (the category above, rules only) and an **AI screening card** (the image models: tongue, retinopathy, foot thermal and ulcer, cataract; no tabular model, no diabetes probability). The ADA card shows the evidence behind the category (each test, value, date, source, which ADA band it falls in) and a plain sentence on why, so a patient or clinician can check it against the standard.
3. The next step is worded in ADA terms (below).
4. A separate screening line says whether ADA suggests testing and when to retest (Table 2.5).
5. Every cut-off is covered by boundary tests, so the classification cannot drift from the standard unnoticed.
6. Everything that reads the old tier keeps working (see "Downstream consumers").

## Non-goals

- No diagnosis. The card is a screening aid and says a clinician confirms the result.
- No new ML. The LightGBM tabular model is retired: it is no longer called anywhere. Removing its model files, loader and tests is a separate cleanup step the builder schedules.
- No gestational diabetes, type 1 staging, monogenic or pancreatic-disease rules.
- No symptom questionnaire. Random glucose is therefore never treated as diagnostic on its own.
- No change to how the image models (retinopathy, foot, ulcer, cataract) score; only how their results reach the tier (below).
- No rewrite of old `RiskAssessment` rows; history keeps its old values.

## Anti-goals (a failure even if the tests pass)

- Telling someone they have, or do not have, diabetes without the confirmation caveat.
- A percentage or "probability of diabetes" reappearing anywhere on the patient screen.
- A category that changes because of a signal ADA does not recognise (tongue image, AI confidence).
- A home meter or CGM reading being treated as a diagnostic test.
- ADA constants living in two languages without a test that proves the copies agree.

## The rules (ADA 2026, Tables 2.1, 2.2 and the confirmation text)

A **test** is one of: HbA1c, fasting plasma glucose (FPG, fasting means at least 8 h without calories), 2-hour plasma glucose in a 75 g OGTT (2hPG), random plasma glucose.

| Test | Prediabetes band | Diabetes band |
|---|---|---|
| HbA1c | 5.7 to 6.4 % | 6.5 % or more |
| FPG | 100 to 125 mg/dL | 126 mg/dL or more |
| 2hPG | 140 to 199 mg/dL | 200 mg/dL or more |
| Random glucose | not used | 200 mg/dL or more counts only with classic symptoms, so it is never used here |

Category, using the tests that count (see "Which values count as tests"):

- **Insufficient data:** no counted HbA1c, FPG or 2hPG within the window.
- **Diabetes (confirmed):** two counted results in the diabetes band, which may be the same test repeated on a different date or two different tests (ADA: the second test "may be either a repeat of the initial test or a different test", in a timely manner).
- **Diabetes range, needs confirmation:** exactly one counted result in the diabetes band, or two different tests that disagree (one at or above the cut-off, one below). ADA: the result above the cut-off is repeated, with attention to factors that affect A1C or glucose. If the disagreeing test is HbA1c and the patient has a hemoglobin variant, anemia, pregnancy, G6PD deficiency, HIV, erythropoietin use or dialysis, glucose criteria should be used; the card shows this as a note, it does not change the category.
- **Prediabetes:** at least one counted result in a prediabetes band and none in a diabetes band.
- **Normal:** all counted results below the prediabetes bands.

Next step by category (plain language, no medical advice beyond what ADA states):

| Category | Next step shown |
|---|---|
| Insufficient data | Add your latest HbA1c and a fasting glucose, or upload a lab report. |
| Normal | Retest at least every 3 years, sooner if risk factors apply. |
| Prediabetes | Retest yearly. Ask your clinician about lifestyle and risk reduction. |
| Diabetes range, needs confirmation | Repeat the test above the cut-off (a different test or a repeat) soon, and see your clinician. If the tests disagree, say so. |
| Diabetes (confirmed) | See your clinician for diagnosis and care planning. |

For results near the threshold ADA advises repeating in 3 to 6 months; the card uses that wording when a single value sits in the top of the prediabetes band: HbA1c 6.2-6.4, FPG 120-125, OGTT2H 190-199. This is the builder's choice of wording only.

### Already-diagnosed patients (author's call, not yet confirmed by the owner)

`diabetes_type` defaults to Type 2 for every profile, so it cannot tell diagnosed from undiagnosed. Add a boolean `diabetes_diagnosed` on the profile (default false, set in signup and the profile page as "A clinician has diagnosed me with diabetes"). When true, the ADA card shows **Known diabetes** (with the type from `diabetes_type`) and shows the latest HbA1c and glucose as monitoring values; it skips the confirmation wording. The tier mapping for known diabetes is high. When false, the rules above apply unchanged.

### Screening line (Table 2.5)

Shown under the category. ADA suggests testing when the person is 35 or older, or has a BMI of 25 or more (23 or more for Asian ancestry) plus at least one risk factor. The app holds only some risk factors: hypertension, heart disease (cardiovascular history), and HDL and triglyceride lab results when uploaded. It does not hold family history, ancestry, PCOS or activity level. The line therefore reads "ADA suggests testing at your age" or "ADA suggests testing based on BMI and hypertension / heart disease" when those facts are present, and otherwise does not claim eligibility. Ancestry is not stored, so the BMI 23 cut-off is never applied; the line says so rather than guessing. The line is informational and does not change the category.

## Which values count as tests

Sources, in order of trust:

1. **Lab-report values** already extracted into `PatientLabResult` (analytes `hba1c` and `glucose` through `monitoring/labs.py` `canonicalize`, with its unit conversion and plausibility ranges). A lab `glucose` value counts as FPG only when its test name marks it as fasting (tokens such as "fasting", "FPG", "a jeun", "jeun", "FBG"); otherwise it is treated as random and not counted. Marked as the author's call: the extracted fields carry no separate fasting flag, so the test name is the only marker.
2. **Profile values** (`hba1c_level`, `blood_glucose_level`), self-entered without a source. HbA1c counts as HbA1c. Glucose counts according to a new context field (below).
Two safeguards found while planning (author's calls, added 2026-10-24):

- **No false confirmation from a duplicate.** A patient who types the HbA1c from a report and also uploads that report would otherwise show two diabetes-band results. For each kind of test, a self-entered profile value is ignored only when a lab-sourced result of that kind in the window is dated on or after the profile value's date (a newer self-entered value is never hidden by an older lab result; it then counts as an unconfirming result). "Diabetes (confirmed)" needs two lab-sourced results (the same test on two dates, or two different tests); self-entered values can reach "Diabetes range, needs confirmation" at most.
- **The profile is patient-entered only.** `monitoring/sync.py` currently copies the newest lab HbA1c and the newest fasting meter reading into the profile fields for the old model. That would feed meter readings into the category and would duplicate lab values. Remove the sync and its callers; the classifier reads labs directly.

3. **Home meter and CGM readings** (`GlucoseReading`, any context) never count. ADA diagnosis uses plasma glucose from a laboratory, and ADA calls point-of-care A1C insufficiently accurate for diagnosis. They are used only for a nudge: when the 14-day set of fasting readings has a median of 126 or more, the card suggests a laboratory fasting glucose.

New field on the profile: `blood_glucose_context`, one of fasting, two_hour_ogtt, random, unknown (default unknown). Existing values become unknown and are treated as random until the patient says otherwise, which means "Insufficient data" for glucose alone. The signup form and the profile page get a selector. The existing 138 would then read as random: not a counted test.

A test counts if its date (observed date for labs, the profile's last-updated for profile values) is within the window. Default window: 12 months for HbA1c and glucose (ADA gives no number; HbA1c reflects about 2 to 3 months, so the card also shows "this is older than 3 months" beside the date). Two results confirm each other only if both are within the window. These numbers are the builder's call unless the owner overrides.

The profile does not record a profile-value date today. The builder adds `glycemic_values_updated_at` set when either value changes, or reuses an existing timestamp if there is one.

## Downstream consumers

The old tier (`low` / `high` / `critical`) is read by the coordination rules, alert generation, the doctor dashboard counts and the progression tracker. Keep those working unchanged by deriving the tier from the category:

| Category | Tier |
|---|---|
| Insufficient data, Normal, Prediabetes | low |
| Diabetes range needs confirmation, Diabetes confirmed | high |

Critical stays reserved for the existing image-model overrides (proliferative or severe retinopathy with confidence 0.75 or more, an active foot ulcer score 0.50 or more, severe cataract). The existing image boosts (moderate retinopathy or moderate cataract lifts to high) stay. The two boosts that depend on the tabular score (`p_tabular >= 0.80` with a retinopathy signal) are replaced by "category is in the diabetes range" with the same image condition.

The LightGBM prediction is no longer called for the tier. The `p_tongue` and `p_tabular` contributions are removed from the blend. `RiskAssessment.score` stays a non-null float for the progression charts; the builder chooses a simple deterministic mapping from tier and category (for example 0.1 low, 0.6 high, 0.95 critical) and old rows keep their old values. Confidence is shown only as "based on these tests", not as a percentage.

The alert generator prompt (`alert_generator.py`) currently builds text from the tier and the probability. It must describe the category and the evidence instead and never mention a probability.

Open: the tongue and image screens still exist and their own results stay visible on their own pages. The risk card lists image screenings that are present as "complication screening" lines with no effect on the category.

## Where it lives (builder's call, constraints only)

- One implementation of the rules. If it must exist in both Django and FastAPI, add a parity test in `backend/contract_tests/` in the style of the patient-access rule.
- The category is computed from current data when the card is read and also whenever a new lab value, profile value or screening triggers a refresh, so it is never stale. The `RiskAssessment` write on refresh keeps feeding coordination and alerts.
- New AI-style routes need consent checks per `AGENTS.md`; this feature adds no AI route.
- New FastAPI SQL is literal and passes `test_sql_schema_contract.py`; the new profile fields need a Django migration first.
- Frontend: the card uses `frontend/lib/queries/` hooks; types come from the generated schemas (`make api-schema`).

## Tests

- Boundary tests for each cut-off on both sides: HbA1c 5.6 / 5.7 / 6.4 / 6.5, FPG 99 / 100 / 125 / 126, 2hPG 139 / 140 / 199 / 200, random 199 / 200 (never counted).
- Every category from every combination of one and two tests, including same test repeated and disagreeing tests.
- Window edges: 12 months minus a day and plus a day; one test in the window and one outside.
- Unknown glucose context never produces a glucose-based diabetes or prediabetes result.
- Glucometer readings never change the category, only the nudge.
- Tier mapping table, and a regression test that an image override still returns critical.
- A test that fails if the strings "probability" or a percentage of diabetes appear in the risk response or card.
- Frontend render test per category.
- The full existing suites stay green.

## Left to the builder

File layout, the choice of Django versus FastAPI for the classifier within the constraints above, the exact wording of the explanation sentences, how `RiskAssessment.score` is mapped, the card layout, and migration naming.
