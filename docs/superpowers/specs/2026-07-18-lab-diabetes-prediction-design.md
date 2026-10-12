# Lab-Results Diabetes Prediction — Design

**Date:** 2026-07-18
**Status:** Approved (Approach A)
**Audience:** Patient-facing
**Build order:** UI first, then API, then OCR bridge

## Problem

Sanadi can already predict diabetes from clinical values — the v8 LightGBM tabular model
(`fastapi_ai/clinic/models/tabular/`, AUC 0.997) reads `age, bmi, HbA1c_level,
blood_glucose_level, hypertension, heart_disease, gender_enc, smoking_enc` and is wrapped in
ADA-2024 guardrails inside `fastapi_ai/monitoring/fusion_v11/glunova_predictor.py`
(HbA1c ≥ 6.5 % or glucose ≥ 126 mg/dL → diabetes; 5.7–6.4 % / 100–125 → prediabetes bracket;
HbA1c + glucose mandatory). But today it is fed only from `PatientProfile.hba1c_level` /
`blood_glucose_level`, typed in once at signup.

Meanwhile the documents OCR pipeline already extracts lab values into
`monitoring.PatientLabResult` (normalized_name, numeric_value, unit, observed_at) — and those
rows never reach the predictor.

This feature bridges the gap: **lab results in (typed or OCR'd) → diabetes prediction out**,
fully integrated with the existing fusion/risk system. No new ML.

## Decisions made

| Question | Decision |
|---|---|
| Input source | Both: OCR'd lab documents auto-feed predictions, AND a patient-facing manual entry form |
| Result flow | Full integration — values update `PatientProfile`, trigger fusion-v11 refresh, persist `RiskAssessment`/`HealthAlert`; instant on-screen answer from the same run |
| Model | Reuse existing v8 tabular model via the fusion pipeline (Approach A) — no standalone predict endpoint, no new model |
| Build order | UI first |

## 1. UI (patient monitoring dashboard)

A **"Lab Check" card** on the patient's monitoring page (`frontend/app/dashboard/monitoring/`
`_page.tsx`, wrapped by the `[locale]` tree), where the risk tier already displays.

- **Form:** HbA1c (%) input; fasting glucose input with mg/dL ⇄ mmol/L unit toggle
  (converted client-side; API receives mg/dL). Client-side range validation
  (HbA1c 3–20 %, glucose 40–600 mg/dL) with inline errors.
- **Result display:** ADA classification badge (Normal / Prediabetes / Diabetes) with the
  threshold that fired (e.g. "HbA1c 6.8 % ≥ 6.5 %"), the fusion risk score (0–1, labeled
  "risk score", not "probability" — it is the fused multi-signal score, not raw model
  output), updated risk tier, and a notice when a health alert was raised for the care team.
- **Lab history strip:** the most recent OCR-extracted HbA1c/glucose values from
  `PatientLabResult` with observed dates, and a one-click "use these values" prefill.
- **i18n:** new keys in `frontend/messages/en.json`, `fr.json`, `ar.json`.
- **API client:** new functions in `frontend/lib/monitoring-api.ts` (uses the existing
  `base()`/`apiPrefix()` cookie-credentialed fetch pattern).

## 2. API (Django)

### `POST /api/v1/monitoring/lab-prediction` — patient role only

Same auth pattern as `RefreshRiskView` (`IsAuthenticated` + `role == "patient"` check).

1. Validate ranges server-side (HbA1c 3–20 %, glucose 40–600 mg/dL); 400 with field-level
   messages otherwise. Accept optional `glucose_unit: "mg/dL" | "mmol/L"` and convert
   (×18.016) server-side as defense in depth.
2. Update `PatientProfile.hba1c_level` and `blood_glucose_level`; stamp
   `PatientProfile.clinical_values_updated_at = now()` — **new nullable DateTimeField,
   one migration** (`users` app). This timestamp powers the OCR precedence rule (§3).
3. Call the existing internal fusion refresh:
   `POST {AI_SERVICE_URL}/monitoring/internal/refresh-tier/{patient_id}` with the
   `X-Internal-Key` header (existing secured pattern).
4. Respond:

```json
{
  "ada_class": "diabetes | prediabetes | normal",
  "ada_reason": "HbA1c 6.8 % ≥ 6.5 %",
  "tier": "low | high | critical | null",
  "score": 0.87,
  "health_alert_id": 123,
  "risk_engine_unavailable": false
}
```

`ada_class`/`ada_reason` are computed in Django with the same fixed ADA thresholds the fusion
predictor uses (≥ 6.5 % or ≥ 126 → diabetes; ≥ 5.7 % or ≥ 100 → prediabetes) so the patient
gets a clinically grounded answer even when the risk engine is down (§4). Duplicating two
constant thresholds is accepted over plumbing a new field through FastAPI.

### `GET /api/v1/monitoring/lab-prediction/latest-labs` — patient role only

Returns the patient's newest HbA1c and glucose `PatientLabResult` rows (value, unit,
observed_at, source document id) for the prefill strip. Implementation note: if the plan
phase finds an existing endpoint already serving these rows, reuse it instead.

## 3. OCR auto-bridge (`documents/services/lab_prediction_bridge.py`)

Called at the end of the documents pipeline, after `_persist_patient_lab_results`.

- **Alias matcher** on `PatientLabResult.normalized_name` (the pipeline lowercases and
  strips punctuation — see `_normalize_lab_name`):
  - HbA1c concept: `hba1c`, `hb a1c`, `hemoglobin a1c`, `glycated hemoglobin`,
    `glycosylated hemoglobin`, `hemoglobine glyquee`, `a1c`
  - Glucose concept: `glucose`, `fasting glucose`, `fasting blood sugar`, `fbs`,
    `blood glucose`, `glycemie`, `glycemie a jeun`, `glucose a jeun`
  - When multiple glucose rows match on the same date, prefer explicitly-fasting names.
- **Unit conversion:** glucose mmol/L → mg/dL (×18.016) when the unit says mmol;
  HbA1c mmol/mol → % (NGSP = 0.09148 × IFCC + 2.152) when the unit says mmol/mol.
- **Precedence rule:** update `PatientProfile` only when the lab row's `observed_at` is
  **newer** than `clinical_values_updated_at` (or the field is null). A fresh manual entry
  is never clobbered by an older uploaded report. On update, stamp
  `clinical_values_updated_at = observed_at`.
- On any profile change → trigger the internal fusion refresh, non-blocking, failures
  logged (same pattern as signup's `_trigger_fusion_refresh` in `core/auth_views.py`).
- **Documented limitation:** OCR cannot verify a glucose value was fasting; generic
  "glucose" is accepted (the model's training data is generic too).

## 4. Error handling

| Failure | Behavior |
|---|---|
| Fusion service down / timeout | 200 with `ada_class` + `tier: null` + `risk_engine_unavailable: true`; UI shows ADA badge with "full risk analysis unavailable right now" |
| Fusion returns PATIENT_INCOMPLETE (missing age/BMI) | 422 listing the missing profile fields, UI links to the profile page |
| Out-of-range / non-numeric input | 400 with field-level messages |
| OCR bridge failure | Logged, never blocks document processing |

## 5. Testing

- **Django endpoint tests:** validation + unit conversion; ADA classification for all three
  classes and both trigger paths (HbA1c-driven, glucose-driven); profile update +
  `clinical_values_updated_at` stamping; fusion-refresh call mocked (success, down,
  PATIENT_INCOMPLETE).
- **Bridge tests:** alias matching (incl. French names), unit conversions, precedence
  (newer lab wins, older lab ignored), fusion trigger fired once per changed profile,
  pipeline unaffected when bridge raises.
- **Frontend:** manual verification (no frontend test infra exists).

## Out of scope

Doctor-facing entry, new model training, non-glycemic labs (lipids, creatinine, …),
eval harnesses, notifying the care-coordination agent directly (the fusion refresh's
HealthAlert already feeds the existing alerting flows).
