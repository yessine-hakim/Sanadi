# Lab-Results Diabetes Prediction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a patient get a diabetes-risk prediction from lab values (HbA1c + fasting glucose) — typed in manually or auto-detected from an uploaded lab report — fully integrated with the existing fusion-v11 risk pipeline (no new ML model).

**Architecture:** A new Django endpoint validates lab values, updates `PatientProfile`, and calls the *existing* internal fusion-refresh route (`POST {AI_SERVICE_URL}/monitoring/internal/refresh-tier/{id}`, already `X-Internal-Key`-gated) to get a tier/score and persist `RiskAssessment`/`HealthAlert`. A pure-function module computes the ADA clinical classification independently, so the patient gets a grounded answer even if the fusion call fails. A new frontend card on the existing monitoring dashboard drives this. Last, a bridge hooked into the OCR pipeline does the same profile-update-and-refresh automatically whenever a newer HbA1c/glucose value is extracted from an uploaded document.

**Tech Stack:** Django REST Framework (backend API), `httpx` (Django → FastAPI internal call), Next.js/React + `next-intl` (frontend), Django `TestCase` + `rest_framework.test.APIRequestFactory`/`force_authenticate` (backend tests).

## Global Constraints

- ADA-2024 thresholds (must match `backend/fastapi_ai/monitoring/fusion_v11/glunova_predictor.py` exactly): HbA1c ≥ 6.5 % **or** glucose ≥ 126 mg/dL → `diabetes`; HbA1c ≥ 5.7 % **or** glucose ≥ 100 mg/dL → `prediabetes`; else `normal`.
- Valid input ranges: HbA1c 3–20 %, glucose 40–600 mg/dL (reject outside this before calling anything else).
- Glucose unit conversion: mmol/L → mg/dL is `value * 18.016`.
- The internal fusion endpoint's raw JSON response uses **uppercase** tier (`"LOW"|"HIGH"|"CRITICAL"`) and the score field is **`p_finale`**, not `"score"` — copy this correctly (an existing view, `RefreshRiskView` in `monitoring/views.py`, has a pre-existing bug reading `data.get("score")`, which is always `None`; do not repeat it).
- Every Django → FastAPI internal call must send header `X-Internal-Key: settings.INTERNAL_API_KEY` (see `backend/fastapi_ai/core/internal_auth.py`).
- Out of scope: doctor-facing entry, new model training, non-glycemic labs, eval harnesses, notifying the care-coordination agent directly.
- Full spec: `docs/superpowers/specs/2026-07-18-lab-diabetes-prediction-design.md`.

---

## Task 1: Add `clinical_values_updated_at` to PatientProfile

**Files:**
- Modify: `backend/django_app/users/models.py`
- Create: `backend/django_app/users/migrations/0007_patientprofile_clinical_values_updated_at.py` (via `makemigrations`, do not hand-write)
- Create: `backend/django_app/users/tests/__init__.py`
- Test: `backend/django_app/users/tests/test_models.py`

**Interfaces:**
- Produces: `PatientProfile.clinical_values_updated_at` — nullable `DateTimeField`. Later tasks read/write this to implement the "newer lab wins" precedence rule.

- [ ] **Step 1: Write the failing test**

Create `backend/django_app/users/tests/__init__.py` (empty file).

Create `backend/django_app/users/tests/test_models.py`:

```python
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase

from users.models import PatientProfile

User = get_user_model()


class PatientProfileClinicalValuesUpdatedAtTests(TestCase):
    def test_field_defaults_to_none(self) -> None:
        user = User.objects.create_user(username="labtest-patient", password="test", role="patient")
        profile = PatientProfile.objects.create(user=user)
        self.assertIsNone(profile.clinical_values_updated_at)

    def test_field_can_be_set(self) -> None:
        from django.utils import timezone

        user = User.objects.create_user(username="labtest-patient-2", password="test", role="patient")
        now = timezone.now()
        profile = PatientProfile.objects.create(user=user, clinical_values_updated_at=now)
        profile.refresh_from_db()
        self.assertEqual(profile.clinical_values_updated_at, now)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test users.tests.test_models -v 2`
Expected: FAIL — `AttributeError` or `TypeError: 'clinical_values_updated_at' is an invalid keyword argument` (field doesn't exist yet).

- [ ] **Step 3: Add the field**

In `backend/django_app/users/models.py`, inside `class PatientProfile(models.Model):`, add after the `allergies` field (before the `age` property):

```python
    # Stamped whenever HbA1c/blood_glucose_level change (manual entry or OCR bridge) —
    # lets the OCR bridge know whether an extracted lab value is newer than the last
    # update, so it never overwrites a fresher manual entry with a stale document.
    clinical_values_updated_at = models.DateTimeField(null=True, blank=True)
```

- [ ] **Step 4: Generate and apply the migration**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py makemigrations users`
Expected output: `Migrations for 'users': users\migrations\0007_patientprofile_clinical_values_updated_at.py - Add field clinical_values_updated_at to patientprofile`

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py migrate users`
Expected: `Applying users.0007_patientprofile_clinical_values_updated_at... OK`

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test users.tests.test_models -v 2`
Expected: `OK` (2 tests passed)

- [ ] **Step 6: Commit**

```bash
git add backend/django_app/users/models.py backend/django_app/users/migrations/0007_patientprofile_clinical_values_updated_at.py backend/django_app/users/tests/__init__.py backend/django_app/users/tests/test_models.py
git commit -m "Add PatientProfile.clinical_values_updated_at for lab-prediction precedence"
```

---

## Task 2: ADA classification + validation + unit conversion (pure functions)

**Files:**
- Create: `backend/django_app/monitoring/lab_prediction.py`
- Create: `backend/django_app/monitoring/tests/__init__.py`
- Test: `backend/django_app/monitoring/tests/test_lab_prediction.py`

**Interfaces:**
- Produces (consumed by Task 3's view and Task 9's OCR bridge):
  - `classify_ada(hba1c: float, glucose_mgdl: float) -> tuple[str, str]` — returns `(ada_class, ada_reason)` where `ada_class` is `"diabetes" | "prediabetes" | "normal"`.
  - `validate_lab_inputs(hba1c: float | None, glucose_mgdl: float | None) -> list[str]` — list of field-level error strings; empty list means valid. Checks both are present, numeric, and within range (HbA1c 3–20, glucose 40–600).
  - `convert_glucose_to_mgdl(value: float, unit: str) -> float` — `unit` is `"mg/dL"` or `"mmol/L"` (case-insensitive); mmol/L values are multiplied by `18.016`.

- [ ] **Step 1: Write the failing tests**

Create `backend/django_app/monitoring/tests/__init__.py` (empty file).

Create `backend/django_app/monitoring/tests/test_lab_prediction.py`:

```python
from __future__ import annotations

from django.test import SimpleTestCase

from monitoring.lab_prediction import (
    classify_ada,
    convert_glucose_to_mgdl,
    validate_lab_inputs,
)


class ClassifyAdaTests(SimpleTestCase):
    def test_diabetes_by_hba1c(self) -> None:
        ada_class, reason = classify_ada(hba1c=6.8, glucose_mgdl=95)
        self.assertEqual(ada_class, "diabetes")
        self.assertIn("6.8", reason)
        self.assertIn("6.5", reason)

    def test_diabetes_by_glucose(self) -> None:
        ada_class, reason = classify_ada(hba1c=5.0, glucose_mgdl=130)
        self.assertEqual(ada_class, "diabetes")
        self.assertIn("130", reason)
        self.assertIn("126", reason)

    def test_prediabetes_by_hba1c(self) -> None:
        ada_class, reason = classify_ada(hba1c=6.0, glucose_mgdl=90)
        self.assertEqual(ada_class, "prediabetes")

    def test_prediabetes_by_glucose(self) -> None:
        ada_class, reason = classify_ada(hba1c=5.0, glucose_mgdl=110)
        self.assertEqual(ada_class, "prediabetes")

    def test_normal(self) -> None:
        ada_class, reason = classify_ada(hba1c=5.2, glucose_mgdl=90)
        self.assertEqual(ada_class, "normal")

    def test_diabetes_thresholds_are_inclusive(self) -> None:
        ada_class, _ = classify_ada(hba1c=6.5, glucose_mgdl=95)
        self.assertEqual(ada_class, "diabetes")
        ada_class, _ = classify_ada(hba1c=5.0, glucose_mgdl=126)
        self.assertEqual(ada_class, "diabetes")


class ValidateLabInputsTests(SimpleTestCase):
    def test_valid_inputs_return_no_errors(self) -> None:
        self.assertEqual(validate_lab_inputs(hba1c=6.0, glucose_mgdl=100), [])

    def test_missing_hba1c(self) -> None:
        errors = validate_lab_inputs(hba1c=None, glucose_mgdl=100)
        self.assertTrue(any("hba1c" in e.lower() for e in errors))

    def test_missing_glucose(self) -> None:
        errors = validate_lab_inputs(hba1c=6.0, glucose_mgdl=None)
        self.assertTrue(any("glucose" in e.lower() for e in errors))

    def test_hba1c_out_of_range(self) -> None:
        errors = validate_lab_inputs(hba1c=25.0, glucose_mgdl=100)
        self.assertTrue(any("hba1c" in e.lower() for e in errors))

    def test_glucose_out_of_range(self) -> None:
        errors = validate_lab_inputs(hba1c=6.0, glucose_mgdl=700)
        self.assertTrue(any("glucose" in e.lower() for e in errors))


class ConvertGlucoseToMgdlTests(SimpleTestCase):
    def test_mgdl_passthrough(self) -> None:
        self.assertEqual(convert_glucose_to_mgdl(100.0, "mg/dL"), 100.0)

    def test_mmol_conversion(self) -> None:
        self.assertAlmostEqual(convert_glucose_to_mgdl(5.83, "mmol/L"), 5.83 * 18.016, places=3)

    def test_unit_is_case_insensitive(self) -> None:
        self.assertAlmostEqual(convert_glucose_to_mgdl(5.83, "MMOL/L"), 5.83 * 18.016, places=3)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test monitoring.tests.test_lab_prediction -v 2`
Expected: FAIL — `ModuleNotFoundError: No module named 'monitoring.lab_prediction'`

- [ ] **Step 3: Implement the module**

Create `backend/django_app/monitoring/lab_prediction.py`:

```python
"""Pure functions for the lab-results diabetes prediction feature.

ADA-2024 thresholds match backend/fastapi_ai/monitoring/fusion_v11/glunova_predictor.py
(ADA_HBA1C_DIAB_LOW=6.5, ADA_GLUCOSE_DIAB_LOW=126, ADA_HBA1C_PREDIAB_LOW=5.7,
ADA_GLUCOSE_PREDIAB_LOW=100) so the on-screen classification always agrees with the
tier the fusion engine will compute from the same values.
"""
from __future__ import annotations

ADA_HBA1C_DIAB_LOW = 6.5
ADA_GLUCOSE_DIAB_LOW = 126.0
ADA_HBA1C_PREDIAB_LOW = 5.7
ADA_GLUCOSE_PREDIAB_LOW = 100.0

HBA1C_MIN = 3.0
HBA1C_MAX = 20.0
GLUCOSE_MGDL_MIN = 40.0
GLUCOSE_MGDL_MAX = 600.0

MMOL_TO_MGDL = 18.016


def classify_ada(hba1c: float, glucose_mgdl: float) -> tuple[str, str]:
    """Return (ada_class, ada_reason). ada_class is 'diabetes'|'prediabetes'|'normal'."""
    if hba1c >= ADA_HBA1C_DIAB_LOW:
        return "diabetes", f"HbA1c {hba1c:g} % ≥ {ADA_HBA1C_DIAB_LOW:g} %"
    if glucose_mgdl >= ADA_GLUCOSE_DIAB_LOW:
        return "diabetes", f"Glucose {glucose_mgdl:g} mg/dL ≥ {ADA_GLUCOSE_DIAB_LOW:g} mg/dL"
    if hba1c >= ADA_HBA1C_PREDIAB_LOW:
        return "prediabetes", f"HbA1c {hba1c:g} % ≥ {ADA_HBA1C_PREDIAB_LOW:g} %"
    if glucose_mgdl >= ADA_GLUCOSE_PREDIAB_LOW:
        return "prediabetes", f"Glucose {glucose_mgdl:g} mg/dL ≥ {ADA_GLUCOSE_PREDIAB_LOW:g} mg/dL"
    return "normal", f"HbA1c {hba1c:g} % and glucose {glucose_mgdl:g} mg/dL are within normal range"


def validate_lab_inputs(hba1c: float | None, glucose_mgdl: float | None) -> list[str]:
    """Return field-level error strings; empty list means the inputs are valid."""
    errors: list[str] = []
    if hba1c is None:
        errors.append("hba1c_level is required")
    elif not (HBA1C_MIN <= hba1c <= HBA1C_MAX):
        errors.append(f"hba1c_level must be between {HBA1C_MIN:g} and {HBA1C_MAX:g}")

    if glucose_mgdl is None:
        errors.append("blood_glucose_level is required")
    elif not (GLUCOSE_MGDL_MIN <= glucose_mgdl <= GLUCOSE_MGDL_MAX):
        errors.append(f"blood_glucose_level must be between {GLUCOSE_MGDL_MIN:g} and {GLUCOSE_MGDL_MAX:g} mg/dL")

    return errors


def convert_glucose_to_mgdl(value: float, unit: str) -> float:
    """Convert a glucose reading to mg/dL. unit is 'mg/dL' or 'mmol/L' (case-insensitive)."""
    if unit.strip().lower() == "mmol/l":
        return value * MMOL_TO_MGDL
    return value
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test monitoring.tests.test_lab_prediction -v 2`
Expected: `OK` (14 tests passed)

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/monitoring/lab_prediction.py backend/django_app/monitoring/tests/__init__.py backend/django_app/monitoring/tests/test_lab_prediction.py
git commit -m "Add ADA classification, validation, unit conversion for lab prediction"
```

---

## Task 3: `LabPredictionView` (Django API endpoint)

**Files:**
- Modify: `backend/django_app/monitoring/views.py`
- Test: `backend/django_app/monitoring/tests/test_lab_prediction_view.py`

**Interfaces:**
- Consumes: `monitoring.lab_prediction.classify_ada`, `validate_lab_inputs`, `convert_glucose_to_mgdl` (Task 2); `users.models.PatientProfile`; `settings.AI_SERVICE_URL`, `settings.INTERNAL_API_KEY`.
- Produces: `LabPredictionView` (DRF `APIView`, `POST` only) registered at `/api/v1/monitoring/lab-prediction` in Task 4. Response body on success:
  `{"ada_class": str, "ada_reason": str, "tier": str | None, "score": float | None, "health_alert_id": int | None, "risk_engine_unavailable": bool}`.

- [ ] **Step 1: Write the failing tests**

Create `backend/django_app/monitoring/tests/test_lab_prediction_view.py`:

```python
from __future__ import annotations

from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from monitoring.views import LabPredictionView
from users.models import PatientProfile

User = get_user_model()


class LabPredictionViewTests(TestCase):
    def setUp(self) -> None:
        self.factory = APIRequestFactory()
        self.patient = User.objects.create_user(username="lab-predict-patient", password="test", role="patient")
        PatientProfile.objects.create(user=self.patient)

    def _post(self, body: dict):
        request = self.factory.post("/api/v1/monitoring/lab-prediction", body, format="json")
        force_authenticate(request, user=self.patient)
        return LabPredictionView.as_view()(request)

    @patch("monitoring.views.httpx.post")
    def test_success_updates_profile_and_calls_fusion(self, mock_post: Mock) -> None:
        mock_post.return_value = Mock(
            status_code=200,
            json=Mock(return_value={"tier": "HIGH", "p_finale": 0.82, "health_alert_id": 55}),
        )
        mock_post.return_value.raise_for_status = Mock(return_value=None)

        response = self._post({"hba1c_level": 6.8, "blood_glucose_level": 130, "glucose_unit": "mg/dL"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["ada_class"], "diabetes")
        self.assertEqual(response.data["tier"], "HIGH")
        self.assertEqual(response.data["score"], 0.82)
        self.assertEqual(response.data["health_alert_id"], 55)
        self.assertFalse(response.data["risk_engine_unavailable"])

        self.patient.patient_profile.refresh_from_db()
        self.assertEqual(float(self.patient.patient_profile.hba1c_level), 6.8)
        self.assertEqual(self.patient.patient_profile.blood_glucose_level, 130)
        self.assertIsNotNone(self.patient.patient_profile.clinical_values_updated_at)

        # Confirm the internal key header was sent.
        self.assertIn("X-Internal-Key", mock_post.call_args.kwargs["headers"])

    @patch("monitoring.views.httpx.post")
    def test_mmol_glucose_is_converted_before_classification(self, mock_post: Mock) -> None:
        mock_post.return_value = Mock(
            status_code=200,
            json=Mock(return_value={"tier": "LOW", "p_finale": 0.1, "health_alert_id": None}),
        )
        mock_post.return_value.raise_for_status = Mock(return_value=None)

        # 7.2 mmol/L * 18.016 = ~129.7 mg/dL -> diabetes range
        response = self._post({"hba1c_level": 5.0, "blood_glucose_level": 7.2, "glucose_unit": "mmol/L"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["ada_class"], "diabetes")
        self.patient.patient_profile.refresh_from_db()
        self.assertAlmostEqual(self.patient.patient_profile.blood_glucose_level, 130, delta=1)

    def test_invalid_hba1c_returns_400(self) -> None:
        response = self._post({"hba1c_level": 99, "blood_glucose_level": 100})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("hba1c" in e.lower() for e in response.data["errors"]))

    def test_missing_fields_returns_400(self) -> None:
        response = self._post({})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(response.data["errors"]), 2)

    @patch("monitoring.views.httpx.post")
    def test_fusion_patient_incomplete_returns_422(self, mock_post: Mock) -> None:
        mock_post.return_value = Mock(
            status_code=200,
            json=Mock(return_value={"error": "PATIENT_INCOMPLETE", "message": "Patient missing date_of_birth."}),
        )
        mock_post.return_value.raise_for_status = Mock(return_value=None)

        response = self._post({"hba1c_level": 6.8, "blood_glucose_level": 130})

        self.assertEqual(response.status_code, 422)
        self.assertIn("date_of_birth", response.data["detail"])
        # Still classified via ADA even though fusion couldn't run.
        self.assertEqual(response.data["ada_class"], "diabetes")

    @patch("monitoring.views.httpx.post", side_effect=Exception("connection refused"))
    def test_fusion_service_down_still_returns_ada_classification(self, mock_post: Mock) -> None:
        response = self._post({"hba1c_level": 6.8, "blood_glucose_level": 130})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["ada_class"], "diabetes")
        self.assertIsNone(response.data["tier"])
        self.assertTrue(response.data["risk_engine_unavailable"])

    def test_non_patient_role_forbidden(self) -> None:
        doctor = User.objects.create_user(username="lab-predict-doctor", password="test", role="doctor")
        request = self.factory.post(
            "/api/v1/monitoring/lab-prediction",
            {"hba1c_level": 6.0, "blood_glucose_level": 100},
            format="json",
        )
        force_authenticate(request, user=doctor)
        response = LabPredictionView.as_view()(request)
        self.assertEqual(response.status_code, 403)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test monitoring.tests.test_lab_prediction_view -v 2`
Expected: FAIL — `ImportError: cannot import name 'LabPredictionView' from 'monitoring.views'`

- [ ] **Step 3: Implement the view**

In `backend/django_app/monitoring/views.py`, change the import line (around line 16):

```python
from users.models import PatientCaregiverLink, PatientProfile, User, UserRole
```

Add the new module import near the top (after other local imports, e.g. after `from documents.services.storage import create_download_payload`):

```python
from monitoring.lab_prediction import classify_ada, convert_glucose_to_mgdl, validate_lab_inputs
```

Add the view class right after `RefreshRiskView` (the class ending around what was line ~789 before this change — search for `class RefreshRiskView` and insert after its closing, before the next class):

```python
class LabPredictionView(APIView):
    """Patient submits HbA1c + glucose -> ADA classification + fusion-v11 risk refresh."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        if getattr(user, "role", None) != "patient":
            return Response(
                {"detail": "Only patients can submit lab values for prediction."},
                status=status.HTTP_403_FORBIDDEN,
            )

        raw_hba1c = request.data.get("hba1c_level")
        raw_glucose = request.data.get("blood_glucose_level")
        glucose_unit = str(request.data.get("glucose_unit") or "mg/dL")

        try:
            hba1c = float(raw_hba1c) if raw_hba1c is not None else None
        except (TypeError, ValueError):
            hba1c = None
        try:
            glucose_raw = float(raw_glucose) if raw_glucose is not None else None
        except (TypeError, ValueError):
            glucose_raw = None

        glucose_mgdl = (
            convert_glucose_to_mgdl(glucose_raw, glucose_unit) if glucose_raw is not None else None
        )

        errors = validate_lab_inputs(hba1c, glucose_mgdl)
        if errors:
            return Response({"errors": errors}, status=status.HTTP_400_BAD_REQUEST)

        ada_class, ada_reason = classify_ada(hba1c, glucose_mgdl)

        profile, _ = PatientProfile.objects.get_or_create(user=user)
        profile.hba1c_level = hba1c
        profile.blood_glucose_level = round(glucose_mgdl)
        profile.clinical_values_updated_at = timezone.now()
        profile.save(update_fields=["hba1c_level", "blood_glucose_level", "clinical_values_updated_at"])

        ai_url = getattr(settings, "AI_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
        url = f"{ai_url}/monitoring/internal/refresh-tier/{user.pk}"

        try:
            resp = httpx.post(url, headers={"X-Internal-Key": settings.INTERNAL_API_KEY}, timeout=30.0)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            return Response(
                {
                    "ada_class": ada_class,
                    "ada_reason": ada_reason,
                    "tier": None,
                    "score": None,
                    "health_alert_id": None,
                    "risk_engine_unavailable": True,
                },
                status=status.HTTP_200_OK,
            )

        if data.get("error") == "PATIENT_INCOMPLETE":
            return Response(
                {
                    "detail": data.get("message", "Additional profile fields are required."),
                    "ada_class": ada_class,
                    "ada_reason": ada_reason,
                },
                status=422,
            )

        return Response(
            {
                "ada_class": ada_class,
                "ada_reason": ada_reason,
                "tier": data.get("tier"),
                "score": data.get("p_finale"),
                "health_alert_id": data.get("health_alert_id"),
                "risk_engine_unavailable": False,
            },
            status=status.HTTP_200_OK,
        )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test monitoring.tests.test_lab_prediction_view -v 2`
Expected: `OK` (7 tests passed)

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/monitoring/views.py backend/django_app/monitoring/tests/test_lab_prediction_view.py
git commit -m "Add LabPredictionView: lab values -> ADA classification + fusion refresh"
```

---

## Task 4: Register the URL route

**Files:**
- Modify: `backend/django_app/monitoring/urls.py`

**Interfaces:**
- Consumes: `LabPredictionView` (Task 3).
- Produces: `POST /api/v1/monitoring/lab-prediction` (named `monitoring-lab-prediction`).

- [ ] **Step 1: Add the import and path**

In `backend/django_app/monitoring/urls.py`, add `LabPredictionView` to the import block and add the path:

```python
from .views import (
    DashboardMyPatientsView,
    DashboardOverviewView,
    LabPredictionView,
    MonitoringAlertsView,
    MonitoringDiseaseProgressionView,
    MonitoringProgressionSummaryView,
    MonitoringRiskStratificationView,
    MonitoringScreeningHistoryView,
    MonitoringTimelineView,
    PatientLabResultsView,
    PatientMedicationsView,
    RefreshRiskView,
)

urlpatterns = [
    path("monitoring/alerts", MonitoringAlertsView.as_view(), name="monitoring-alerts"),
    path("monitoring/refresh-risk", RefreshRiskView.as_view(), name="monitoring-refresh-risk"),
    path("monitoring/lab-prediction", LabPredictionView.as_view(), name="monitoring-lab-prediction"),
    path("monitoring/timeline", MonitoringTimelineView.as_view(), name="monitoring-timeline"),
    path("monitoring/progression", MonitoringProgressionSummaryView.as_view(), name="monitoring-progression"),
    path("monitoring/risk-stratification", MonitoringRiskStratificationView.as_view(), name="monitoring-risk-stratification"),
    path("monitoring/screening-history", MonitoringScreeningHistoryView.as_view(), name="monitoring-screening-history"),
    path("monitoring/disease-progression", MonitoringDiseaseProgressionView.as_view(), name="monitoring-disease-progression"),
    path("lab-results", PatientLabResultsView.as_view(), name="monitoring-lab-results"),
    path("medications", PatientMedicationsView.as_view(), name="monitoring-medications"),
    path("dashboard/overview", DashboardOverviewView.as_view(), name="dashboard-overview"),
    path("dashboard/my-patients", DashboardMyPatientsView.as_view(), name="dashboard-my-patients"),
]
```

- [ ] **Step 2: Verify the URL resolves**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py shell -c "from django.urls import reverse; print(reverse('monitoring-lab-prediction'))"`
Expected: `/api/v1/monitoring/lab-prediction` (confirm the exact prefix by checking `core/urls.py`'s include path if this differs)

- [ ] **Step 3: Re-run the full monitoring test suite**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test monitoring -v 2`
Expected: `OK`, all tests pass (Task 2 + Task 3 tests plus any pre-existing monitoring tests).

- [ ] **Step 4: Commit**

```bash
git add backend/django_app/monitoring/urls.py
git commit -m "Register POST /monitoring/lab-prediction route"
```

---

## Task 5: Frontend API client

**No new "latest-labs" endpoint needed:** the spec called for a `GET .../lab-prediction/latest-labs` endpoint for the prefill strip, but `PatientLabResultsView` (`GET /api/v1/lab-results`, existing) already returns every field required — `normalized_name`, `numeric_value`, `unit`, `observed_at`. The monitoring page already calls this via `listLabResults(patientId)` into its `labResults` state (`frontend/app/dashboard/monitoring/_page.tsx`, existing `useEffect`). Task 6/7 reuse that state directly instead of adding a second endpoint — this is the exact substitution the spec's §2 flagged as acceptable.

**Files:**
- Modify: `frontend/lib/monitoring-api.ts`

**Interfaces:**
- Produces: `LabPredictionResult` type and `submitLabPrediction(payload)` function, consumed by Task 6's component.

- [ ] **Step 1: Add the type and function**

In `frontend/lib/monitoring-api.ts`, add near the bottom of the file (after `getDiseaseProgression`):

```typescript
export type LabPredictionResult = {
  ada_class: 'diabetes' | 'prediabetes' | 'normal'
  ada_reason: string
  tier: 'LOW' | 'HIGH' | 'CRITICAL' | null
  score: number | null
  health_alert_id: number | null
  risk_engine_unavailable: boolean
}

export type LabPredictionError = {
  errors?: string[]
  detail?: string
}

async function postJson<T>(path: string, body: unknown) {
  const response = await fetch(`${base()}${apiPrefix()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(body),
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const err = new Error('lab_prediction_failed') as Error & { payload?: LabPredictionError; status?: number }
    err.payload = payload as LabPredictionError
    err.status = response.status
    throw err
  }
  return payload as T
}

export async function submitLabPrediction(
  hba1cLevel: number,
  bloodGlucoseLevel: number,
  glucoseUnit: 'mg/dL' | 'mmol/L',
) {
  return postJson<LabPredictionResult>('/monitoring/lab-prediction', {
    hba1c_level: hba1cLevel,
    blood_glucose_level: bloodGlucoseLevel,
    glucose_unit: glucoseUnit,
  })
}
```

- [ ] **Step 2: Type-check**

Run: `cd frontend && pnpm exec tsc --noEmit`
Expected: no new errors introduced (pre-existing errors, if any, are unaffected).

- [ ] **Step 3: Commit**

```bash
git add frontend/lib/monitoring-api.ts
git commit -m "Add submitLabPrediction API client function"
```

---

## Task 6: `LabCheckCard` component

**Files:**
- Create: `frontend/components/monitoring/lab-check-card.tsx`

**Interfaces:**
- Consumes: `submitLabPrediction`, `LabPredictionResult`, `LabPredictionError` (Task 5); `PatientLabResultRow` (existing type in `monitoring-api.ts`) for the prefill strip.
- Produces: `LabCheckCard` component with props `{ latestLabs: PatientLabResultRow[]; onPredicted: (result: LabPredictionResult) => void }`. Consumed by Task 7.

- [ ] **Step 1: Write the component**

Create `frontend/components/monitoring/lab-check-card.tsx`:

```tsx
'use client'

import { useMemo, useState } from 'react'
import { Activity, AlertTriangle, CheckCircle2, Loader2 } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  submitLabPrediction,
  type LabPredictionError,
  type LabPredictionResult,
  type PatientLabResultRow,
} from '@/lib/monitoring-api'

const HBA1C_ALIASES = ['hba1c', 'hb a1c', 'hemoglobin a1c', 'glycated hemoglobin', 'glycosylated hemoglobin', 'hemoglobine glyquee', 'a1c']
const GLUCOSE_ALIASES = ['glucose', 'fasting glucose', 'fasting blood sugar', 'fbs', 'blood glucose', 'glycemie', 'glycemie a jeun', 'glucose a jeun']

function findLatest(labs: PatientLabResultRow[], aliases: string[]): PatientLabResultRow | null {
  const matches = labs.filter((l) => aliases.includes((l.normalized_name || '').toLowerCase()))
  if (matches.length === 0) return null
  return matches.reduce((latest, cur) =>
    new Date(cur.observed_at || 0).getTime() > new Date(latest.observed_at || 0).getTime() ? cur : latest,
  )
}

const ADA_THEME: Record<LabPredictionResult['ada_class'], { label: string; cls: string; Icon: typeof CheckCircle2 }> = {
  normal: { label: 'Normal', cls: 'bg-health-success/10 text-health-success border-health-success/30', Icon: CheckCircle2 },
  prediabetes: { label: 'Prediabetes', cls: 'bg-amber-500/10 text-amber-600 border-amber-500/30', Icon: AlertTriangle },
  diabetes: { label: 'Diabetes', cls: 'bg-destructive/10 text-destructive border-destructive/30', Icon: AlertTriangle },
}

export function LabCheckCard({
  latestLabs,
  onPredicted,
}: {
  latestLabs: PatientLabResultRow[]
  onPredicted: (result: LabPredictionResult) => void
}) {
  const [hba1c, setHba1c] = useState('')
  const [glucose, setGlucose] = useState('')
  const [glucoseUnit, setGlucoseUnit] = useState<'mg/dL' | 'mmol/L'>('mg/dL')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<string[]>([])
  const [result, setResult] = useState<LabPredictionResult | null>(null)

  const latestHba1c = useMemo(() => findLatest(latestLabs, HBA1C_ALIASES), [latestLabs])
  const latestGlucose = useMemo(() => findLatest(latestLabs, GLUCOSE_ALIASES), [latestLabs])

  const canPrefill = latestHba1c || latestGlucose

  function usePrefill() {
    if (latestHba1c?.numeric_value != null) setHba1c(String(latestHba1c.numeric_value))
    if (latestGlucose?.numeric_value != null) {
      setGlucose(String(latestGlucose.numeric_value))
      const unit = (latestGlucose.unit || '').toLowerCase()
      setGlucoseUnit(unit.includes('mmol') ? 'mmol/L' : 'mg/dL')
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setFieldErrors([])
    setResult(null)

    const hba1cNum = Number(hba1c)
    const glucoseNum = Number(glucose)
    if (!hba1c || Number.isNaN(hba1cNum) || !glucose || Number.isNaN(glucoseNum)) {
      setFieldErrors(['Enter both HbA1c and glucose as numbers.'])
      return
    }

    setSubmitting(true)
    try {
      const payload = await submitLabPrediction(hba1cNum, glucoseNum, glucoseUnit)
      setResult(payload)
      onPredicted(payload)
    } catch (err) {
      const typed = err as Error & { payload?: LabPredictionError }
      if (typed.payload?.errors?.length) {
        setFieldErrors(typed.payload.errors)
      } else if (typed.payload?.detail) {
        setError(typed.payload.detail)
      } else {
        setError('Prediction failed. Please try again.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Activity className="h-5 w-5 text-primary" />
          Lab Check
        </CardTitle>
        <CardDescription>Enter your latest HbA1c and fasting glucose for an instant diabetes risk check.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {canPrefill ? (
          <button
            type="button"
            onClick={usePrefill}
            className="text-xs text-primary underline underline-offset-2"
          >
            Use values from{' '}
            {latestHba1c ? `HbA1c (${new Date(latestHba1c.observed_at || '').toLocaleDateString()})` : ''}
            {latestHba1c && latestGlucose ? ' / ' : ''}
            {latestGlucose ? `Glucose (${new Date(latestGlucose.observed_at || '').toLocaleDateString()})` : ''}
          </button>
        ) : null}

        <form onSubmit={handleSubmit} className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="lab-check-hba1c">HbA1c (%)</Label>
            <Input
              id="lab-check-hba1c"
              type="number"
              step="0.1"
              min={3}
              max={20}
              value={hba1c}
              onChange={(e) => setHba1c(e.target.value)}
              placeholder="e.g. 6.2"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="lab-check-glucose">Fasting glucose</Label>
            <div className="flex gap-2">
              <Input
                id="lab-check-glucose"
                type="number"
                step="0.1"
                value={glucose}
                onChange={(e) => setGlucose(e.target.value)}
                placeholder="e.g. 105"
                className="flex-1"
              />
              <select
                value={glucoseUnit}
                onChange={(e) => setGlucoseUnit(e.target.value as 'mg/dL' | 'mmol/L')}
                className="rounded-md border bg-background px-2 text-sm"
              >
                <option value="mg/dL">mg/dL</option>
                <option value="mmol/L">mmol/L</option>
              </select>
            </div>
          </div>

          {fieldErrors.length > 0 ? (
            <div className="sm:col-span-2 text-sm text-destructive">
              {fieldErrors.map((msg, i) => (
                <p key={i}>{msg}</p>
              ))}
            </div>
          ) : null}
          {error ? <p className="sm:col-span-2 text-sm text-destructive">{error}</p> : null}

          <div className="sm:col-span-2">
            <Button type="submit" disabled={submitting}>
              {submitting ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
              Check my risk
            </Button>
          </div>
        </form>

        {result ? (
          <div className="rounded-lg border p-4 space-y-2">
            <Badge variant="outline" className={ADA_THEME[result.ada_class].cls}>
              {ADA_THEME[result.ada_class].label}
            </Badge>
            <p className="text-sm text-muted-foreground">{result.ada_reason}</p>
            {result.risk_engine_unavailable ? (
              <p className="text-xs text-amber-600">Full risk analysis is unavailable right now — this classification is based on ADA clinical thresholds only.</p>
            ) : (
              <p className="text-xs text-muted-foreground">
                Updated risk tier: <strong>{result.tier}</strong>
                {result.health_alert_id ? ' — your care team has been notified.' : ''}
              </p>
            )}
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
```

- [ ] **Step 2: Type-check**

Run: `cd frontend && pnpm exec tsc --noEmit`
Expected: no new errors. If `Input`/`Label` don't exist at those import paths, check `frontend/components/ui/` for the actual exported names and fix the imports before proceeding.

- [ ] **Step 3: Commit**

```bash
git add frontend/components/monitoring/lab-check-card.tsx
git commit -m "Add LabCheckCard component"
```

---

## Task 7: Wire `LabCheckCard` into the monitoring page

**Files:**
- Modify: `frontend/app/dashboard/monitoring/_page.tsx`

**Interfaces:**
- Consumes: `LabCheckCard` (Task 6); existing `labResults` state (already populated by `listLabResults`, line ~197-206) and `getRiskStratification` (already imported).

- [ ] **Step 1: Add the dynamic import**

Near the other `dynamic()` imports (around line 87-90), add:

```typescript
const LabCheckCard = dynamic(
  () => import('@/components/monitoring/lab-check-card').then((m) => ({ default: m.LabCheckCard })),
  { ssr: false },
)
```

- [ ] **Step 2: Render the card for patients, refresh risk stratification on success**

Find the `<RiskStratificationCard ... />` render call (around line 330-336) and add the new card immediately before it, patient-only:

```tsx
{user?.role === 'patient' && (
  <LabCheckCard
    latestLabs={labResults}
    onPredicted={() => {
      void getRiskStratification(patientId)
        .then((payload) => setRiskStrat(payload))
        .catch(() => {
          /* keep showing the last known risk stratification on refresh failure */
        })
    }}
  />
)}
```

- [ ] **Step 3: Manual verification**

Run: `cd frontend && pnpm dev`, then in a browser:
1. Log in as a patient.
2. Navigate to the monitoring dashboard.
3. Confirm the "Lab Check" card renders above the risk assessment card.
4. Submit HbA1c `6.8`, glucose `130 mg/dL` — confirm the result shows "Diabetes" with the correct reason text, and that the "Current Risk Assessment" card above updates its tier/score shortly after (network tab: a follow-up `GET .../risk-stratification` call fires).
5. Submit an out-of-range value (e.g. HbA1c `30`) — confirm inline validation error, no network call for prediction.
6. If any `PatientLabResult` rows exist for this patient with HbA1c/glucose names, confirm the "Use values from..." prefill link appears and populates the fields correctly.

- [ ] **Step 4: Commit**

```bash
git add frontend/app/dashboard/monitoring/_page.tsx
git commit -m "Wire LabCheckCard into the monitoring dashboard"
```

---

## Task 8: i18n keys

**Files:**
- Modify: `frontend/messages/en.json`
- Modify: `frontend/messages/fr.json`
- Modify: `frontend/messages/ar.json`

**Interfaces:**
- None (static translation strings). This task is optional polish if Task 6/7 used hardcoded English strings for speed — do it before considering the feature done, since every other string on this page goes through `useTranslations`.

- [ ] **Step 1: Add keys to `en.json`**

In the `monitoring` namespace (alongside `labResults`, `labResultsDesc`), add:

```json
"labCheckTitle": "Lab Check",
"labCheckDesc": "Enter your latest HbA1c and fasting glucose for an instant diabetes risk check.",
"labCheckHba1cLabel": "HbA1c (%)",
"labCheckGlucoseLabel": "Fasting glucose",
"labCheckSubmit": "Check my risk",
"labCheckUsePrefill": "Use values from",
"labCheckAdaNormal": "Normal",
"labCheckAdaPrediabetes": "Prediabetes",
"labCheckAdaDiabetes": "Diabetes",
"labCheckRiskEngineDown": "Full risk analysis is unavailable right now — this classification is based on ADA clinical thresholds only.",
"labCheckUpdatedTier": "Updated risk tier",
"labCheckCareTeamNotified": "Your care team has been notified.",
"labCheckInvalidNumbers": "Enter both HbA1c and glucose as numbers.",
"labCheckGenericError": "Prediction failed. Please try again."
```

- [ ] **Step 2: Add French translations to `fr.json`** (same key names, same nesting)

```json
"labCheckTitle": "Contrôle des analyses",
"labCheckDesc": "Entrez votre dernière HbA1c et votre glycémie à jeun pour une évaluation instantanée du risque de diabète.",
"labCheckHba1cLabel": "HbA1c (%)",
"labCheckGlucoseLabel": "Glycémie à jeun",
"labCheckSubmit": "Vérifier mon risque",
"labCheckUsePrefill": "Utiliser les valeurs de",
"labCheckAdaNormal": "Normal",
"labCheckAdaPrediabetes": "Prédiabète",
"labCheckAdaDiabetes": "Diabète",
"labCheckRiskEngineDown": "L'analyse de risque complète est indisponible pour le moment — cette classification repose uniquement sur les seuils cliniques de l'ADA.",
"labCheckUpdatedTier": "Niveau de risque mis à jour",
"labCheckCareTeamNotified": "Votre équipe soignante a été informée.",
"labCheckInvalidNumbers": "Saisissez l'HbA1c et la glycémie sous forme de nombres.",
"labCheckGenericError": "Échec de la prédiction. Veuillez réessayer."
```

- [ ] **Step 3: Add Arabic translations to `ar.json`** (same key names, same nesting; RTL handled globally by the existing layout)

```json
"labCheckTitle": "فحص التحاليل",
"labCheckDesc": "أدخل آخر قيمة لديك لـ HbA1c وسكر الدم الصائم للحصول على تقييم فوري لخطر الإصابة بالسكري.",
"labCheckHba1cLabel": "HbA1c (%)",
"labCheckGlucoseLabel": "سكر الدم الصائم",
"labCheckSubmit": "تحقق من خطري",
"labCheckUsePrefill": "استخدم القيم من",
"labCheckAdaNormal": "طبيعي",
"labCheckAdaPrediabetes": "مقدمات السكري",
"labCheckAdaDiabetes": "سكري",
"labCheckRiskEngineDown": "تحليل الخطر الكامل غير متوفر حاليًا — هذا التصنيف يعتمد فقط على معايير جمعية السكري الأمريكية السريرية.",
"labCheckUpdatedTier": "مستوى الخطر المحدث",
"labCheckCareTeamNotified": "تم إخطار فريق الرعاية الخاص بك.",
"labCheckInvalidNumbers": "أدخل كلاً من HbA1c والسكر كأرقام.",
"labCheckGenericError": "فشل التنبؤ. حاول مرة أخرى."
```

- [ ] **Step 4: Wire the keys into `LabCheckCard`**

In `frontend/components/monitoring/lab-check-card.tsx`, add `import { useTranslations } from 'next-intl'` and `const t = useTranslations('monitoring')` at the top of the component, then replace every hardcoded string used in Task 6 with the matching `t('labCheck...')` call (e.g. `Lab Check` → `t('labCheckTitle')`, the `CardDescription` text → `t('labCheckDesc')`, button label → `t('labCheckSubmit')`, error strings → `t('labCheckInvalidNumbers')` / `t('labCheckGenericError')`, ADA badge labels → `t('labCheckAdaNormal' | 'labCheckAdaPrediabetes' | 'labCheckAdaDiabetes')` keyed off `result.ada_class`).

- [ ] **Step 5: Verify all three JSON files still parse**

Run: `cd frontend && node -e "['en','fr','ar'].forEach(l => require('./messages/'+l+'.json'))" && echo "all valid JSON"`
Expected: `all valid JSON`

- [ ] **Step 6: Commit**

```bash
git add frontend/messages/en.json frontend/messages/fr.json frontend/messages/ar.json frontend/components/monitoring/lab-check-card.tsx
git commit -m "Add i18n strings for Lab Check card (en/fr/ar)"
```

---

## Task 9: OCR auto-bridge

**Files:**
- Create: `backend/django_app/documents/services/lab_prediction_bridge.py`
- Test: `backend/django_app/documents/tests/test_lab_prediction_bridge.py`

**Interfaces:**
- Consumes: `monitoring.lab_prediction.classify_ada` is NOT needed here (the bridge only updates the profile and triggers a refresh; classification is computed on-demand by `LabPredictionView`/`RefreshRiskView`, not stored). Consumes `monitoring.models.PatientLabResult`, `users.models.PatientProfile`, `monitoring.lab_prediction.convert_glucose_to_mgdl`.
- Produces: `maybe_update_clinical_values_from_labs(patient) -> bool` — returns `True` if the profile was updated (and a fusion refresh was triggered), `False` otherwise. Consumed by Task 10.

- [ ] **Step 1: Write the failing tests**

Create `backend/django_app/documents/tests/test_lab_prediction_bridge.py`:

```python
from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from documents.models import MedicalDocument
from documents.services.lab_prediction_bridge import maybe_update_clinical_values_from_labs
from monitoring.models import PatientLabResult
from users.models import PatientProfile

User = get_user_model()


class LabPredictionBridgeTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="bridge-patient", password="test", role="patient")
        self.profile = PatientProfile.objects.create(user=self.patient)
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="labs.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/labs.pdf",
            processing_status=MedicalDocument.ProcessingStatus.COMPLETED,
        )

    def _make_lab(self, normalized_name: str, numeric_value: float, unit: str, observed_at):
        return PatientLabResult.objects.create(
            patient=self.patient,
            source_document=self.doc,
            test_name=normalized_name,
            normalized_name=normalized_name,
            value=str(numeric_value),
            numeric_value=numeric_value,
            unit=unit,
            observed_at=observed_at,
        )

    @patch("documents.services.lab_prediction_bridge.httpx.post")
    def test_updates_profile_from_hba1c_and_glucose_labs(self, mock_post: Mock) -> None:
        mock_post.return_value = Mock(status_code=200)
        mock_post.return_value.raise_for_status = Mock(return_value=None)

        now = timezone.now()
        self._make_lab("hba1c", 7.2, "%", now)
        self._make_lab("glucose", 5.83, "mmol/L", now)

        updated = maybe_update_clinical_values_from_labs(self.patient)

        self.assertTrue(updated)
        self.profile.refresh_from_db()
        self.assertEqual(float(self.profile.hba1c_level), 7.2)
        self.assertAlmostEqual(self.profile.blood_glucose_level, round(5.83 * 18.016), delta=1)
        self.assertIsNotNone(self.profile.clinical_values_updated_at)
        mock_post.assert_called_once()

    def test_no_matching_labs_returns_false(self) -> None:
        self._make_lab("creatinine", 71.6, "umol/L", timezone.now())
        updated = maybe_update_clinical_values_from_labs(self.patient)
        self.assertFalse(updated)

    @patch("documents.services.lab_prediction_bridge.httpx.post")
    def test_older_lab_does_not_overwrite_newer_manual_entry(self, mock_post: Mock) -> None:
        recent = timezone.now()
        older = recent - timedelta(days=10)

        self.profile.hba1c_level = 5.0
        self.profile.blood_glucose_level = 90
        self.profile.clinical_values_updated_at = recent
        self.profile.save()

        self._make_lab("hba1c", 9.0, "%", older)
        self._make_lab("glucose", 200, "mg/dL", older)

        updated = maybe_update_clinical_values_from_labs(self.patient)

        self.assertFalse(updated)
        self.profile.refresh_from_db()
        self.assertEqual(float(self.profile.hba1c_level), 5.0)
        mock_post.assert_not_called()

    @patch("documents.services.lab_prediction_bridge.httpx.post")
    def test_missing_one_of_the_two_concepts_does_not_update(self, mock_post: Mock) -> None:
        self._make_lab("hba1c", 7.2, "%", timezone.now())
        # No glucose lab present.
        updated = maybe_update_clinical_values_from_labs(self.patient)
        self.assertFalse(updated)
        mock_post.assert_not_called()

    @patch("documents.services.lab_prediction_bridge.httpx.post", side_effect=Exception("network error"))
    def test_fusion_trigger_failure_does_not_raise(self, mock_post: Mock) -> None:
        now = timezone.now()
        self._make_lab("hba1c", 7.2, "%", now)
        self._make_lab("glucose", 130, "mg/dL", now)

        updated = maybe_update_clinical_values_from_labs(self.patient)

        self.assertTrue(updated)  # profile IS updated even if the refresh ping fails
        self.profile.refresh_from_db()
        self.assertEqual(float(self.profile.hba1c_level), 7.2)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents.tests.test_lab_prediction_bridge -v 2`
Expected: FAIL — `ModuleNotFoundError: No module named 'documents.services.lab_prediction_bridge'`

- [ ] **Step 3: Implement the bridge**

Create `backend/django_app/documents/services/lab_prediction_bridge.py`:

```python
"""OCR -> diabetes-prediction bridge.

Called after documents/services/pipeline.py persists PatientLabResult rows.
When a newer HbA1c AND glucose value are both present for the patient, updates
PatientProfile and triggers the same internal fusion refresh the manual
Lab Check form uses (monitoring.views.LabPredictionView) -- one prediction
pipeline, two ways to feed it.
"""
from __future__ import annotations

import logging

import httpx
from django.conf import settings
from django.contrib.auth import get_user_model

from monitoring.lab_prediction import convert_glucose_to_mgdl
from monitoring.models import PatientLabResult
from users.models import PatientProfile

logger = logging.getLogger(__name__)

User = get_user_model()

_HBA1C_ALIASES = frozenset({
    "hba1c", "hb a1c", "hemoglobin a1c", "glycated hemoglobin",
    "glycosylated hemoglobin", "hemoglobine glyquee", "a1c",
})
_GLUCOSE_ALIASES = frozenset({
    "glucose", "fasting glucose", "fasting blood sugar", "fbs",
    "blood glucose", "glycemie", "glycemie a jeun", "glucose a jeun",
})


def _latest(patient, aliases: frozenset[str]) -> PatientLabResult | None:
    return (
        PatientLabResult.objects.filter(patient=patient, normalized_name__in=aliases)
        .exclude(numeric_value__isnull=True)
        .order_by("-observed_at")
        .first()
    )


def _trigger_fusion_refresh(patient_id: int) -> None:
    ai_url = getattr(settings, "AI_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    url = f"{ai_url}/monitoring/internal/refresh-tier/{patient_id}"
    try:
        resp = httpx.post(url, headers={"X-Internal-Key": settings.INTERNAL_API_KEY}, timeout=30.0)
        resp.raise_for_status()
    except Exception as exc:
        logger.warning("lab_prediction_bridge: fusion refresh ping failed for patient %s: %s", patient_id, exc)


def maybe_update_clinical_values_from_labs(patient) -> bool:
    """Update PatientProfile.hba1c_level/blood_glucose_level from the patient's
    newest matching PatientLabResult rows, if both concepts are present and
    newer than the profile's last update. Returns True if the profile changed.
    """
    hba1c_lab = _latest(patient, _HBA1C_ALIASES)
    glucose_lab = _latest(patient, _GLUCOSE_ALIASES)
    if hba1c_lab is None or glucose_lab is None:
        return False

    lab_observed_at = max(
        t for t in (hba1c_lab.observed_at, glucose_lab.observed_at) if t is not None
    )

    profile, _ = PatientProfile.objects.get_or_create(user=patient)
    if profile.clinical_values_updated_at is not None and lab_observed_at <= profile.clinical_values_updated_at:
        return False

    glucose_mgdl = convert_glucose_to_mgdl(float(glucose_lab.numeric_value), glucose_lab.unit or "mg/dL")

    profile.hba1c_level = float(hba1c_lab.numeric_value)
    profile.blood_glucose_level = round(glucose_mgdl)
    profile.clinical_values_updated_at = lab_observed_at
    profile.save(update_fields=["hba1c_level", "blood_glucose_level", "clinical_values_updated_at"])

    _trigger_fusion_refresh(patient.pk)
    return True
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents.tests.test_lab_prediction_bridge -v 2`
Expected: `OK` (5 tests passed)

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/documents/services/lab_prediction_bridge.py backend/django_app/documents/tests/test_lab_prediction_bridge.py
git commit -m "Add OCR-to-diabetes-prediction bridge"
```

---

## Task 10: Wire the bridge into the documents pipeline

**Files:**
- Modify: `backend/django_app/documents/services/pipeline.py`
- Modify: `backend/django_app/documents/tests/test_pipeline_lab_results.py`

**Interfaces:**
- Consumes: `maybe_update_clinical_values_from_labs` (Task 9).

- [ ] **Step 1: Write the failing test**

In `backend/django_app/documents/tests/test_pipeline_lab_results.py`, add a new test to the existing `PipelineLabResultPersistenceTests` class:

```python
    @patch("documents.services.pipeline.maybe_update_clinical_values_from_labs")
    @patch("documents.services.pipeline.upload_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_pipeline_calls_lab_prediction_bridge_after_persisting_labs(
        self,
        mock_client_class: Mock,
        mock_upload_medical_file: Mock,
        mock_bridge: Mock,
    ) -> None:
        mock_upload_medical_file.return_value = None

        mock_response = Mock()
        mock_response.json.return_value = {
            "raw_ocr_text": "HEMOGLOBINE GLYQUEE 7.20 %",
            "extracted_json": {
                "document_type": "lab_report",
                "date": "2026-03-31",
                "labs": [{"name": "HbA1c", "value": "7.20", "unit": "%"}],
            },
            "extracted_json_rules": {"document_type": "lab_report"},
            "field_evidence": {},
            "status": "ok",
        }
        mock_response.raise_for_status.return_value = None

        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=None)
        mock_client.post.return_value = mock_response
        mock_client_class.return_value = mock_client

        process_document_upload(self.doc, b"%PDF", "application/pdf")

        mock_bridge.assert_called_once_with(self.patient)
```

Add `from unittest.mock import Mock, patch` is already imported at the top of this file (confirmed in Task 9's context) — no new import needed there.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents.tests.test_pipeline_lab_results.PipelineLabResultPersistenceTests.test_pipeline_calls_lab_prediction_bridge_after_persisting_labs -v 2`
Expected: FAIL — `AssertionError: Expected 'maybe_update_clinical_values_from_labs' to have been called once. Called 0 times.` (or a patch-target `AttributeError` since the pipeline doesn't import it yet)

- [ ] **Step 3: Wire it in**

In `backend/django_app/documents/services/pipeline.py`, add the import (alongside the existing `from .storage import upload_medical_file`):

```python
from .lab_prediction_bridge import maybe_update_clinical_values_from_labs
```

Modify the end of `process_document_upload` (the two lines inside the `with transaction.atomic():` block):

```python
        _persist_patient_medications(doc, merged)
        _persist_patient_lab_results(doc, merged)

    try:
        maybe_update_clinical_values_from_labs(doc.patient)
    except Exception:
        logger.warning("lab_prediction_bridge failed for patient %s", doc.patient_id, exc_info=True)
```

Note the bridge call moves **outside** the `with transaction.atomic():` block (it does its own independent save + HTTP call, matching the non-blocking pattern already used elsewhere in this codebase — it should never roll back the document's own commit if it fails, and it commits the profile update as its own separate write).

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents.tests.test_pipeline_lab_results -v 2`
Expected: `OK` (3 tests passed — the 2 pre-existing plus the new one)

- [ ] **Step 5: Run the full backend test suite**

Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test -v 2`
Expected: `OK`, no regressions anywhere.

- [ ] **Step 6: Commit**

```bash
git add backend/django_app/documents/services/pipeline.py backend/django_app/documents/tests/test_pipeline_lab_results.py
git commit -m "Trigger lab-prediction bridge after OCR persists lab results"
```

---

## Final check

- [ ] Re-read `docs/superpowers/specs/2026-07-18-lab-diabetes-prediction-design.md` section by section and confirm each requirement maps to a completed task above.
- [ ] Manually exercise the full loop once end-to-end: upload a lab report PDF/image containing an HbA1c or glucose value as a patient, confirm `PatientProfile` updates and the monitoring dashboard's risk tier changes without any manual form submission — then submit the manual Lab Check form with a **different, newer** value and confirm it takes precedence over what the document set.
