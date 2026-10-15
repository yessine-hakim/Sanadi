# Typed API Contracts (phase 4a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The frontend's types for every backend endpoint it calls are generated from the backends' OpenAPI schemas, behind one typed client, with a CI job that fails when the committed schemas or types drift.

**Architecture:**
- Django publishes an OpenAPI schema (`drf-spectacular`) for an explicit allowlist of operations; FastAPI publishes its full schema from `app.openapi()`.
- Both schemas and the TypeScript types generated from them (`openapi-typescript`) are committed under `frontend/lib/api/`. `frontend/lib/api/client.ts` wraps `openapi-fetch`.
- Two pilot modules (`documents-api`, `wellness-api`) move to the typed client; the other modules are untouched.

**Tech Stack:** drf-spectacular 0.30, Django 5.2 + DRF, FastAPI, `openapi-typescript` 7.13.0, `openapi-fetch` 0.17.0, Vitest, pnpm, uv, GitHub Actions.

**Spec:** [docs/superpowers/specs/2026-10-15-typed-api-contracts-design.md](../specs/2026-10-15-typed-api-contracts-design.md)

## Global Constraints

- **Allowlist is explicit:** Django operations enter the schema only if `(METHOD, path)` is in `core.api_schema.ALLOWED_OPERATIONS`. The pilot allowlist is exactly the 10 operations in Tasks 1 (four) and 2 (six); nothing else.
- **Spec correction (controller ruling, supersedes spec section 2 wording "the view returns through it"):** views are NOT rewired. A documenting serializer plus `@extend_schema` declares the shape, and a conformance test proves the view's real output matches it. View output must not change.
- **Spec correction (controller ruling, supersedes spec section 4 "refresh behaviour"):** the typed client uses the injected `fetch`, defaulting to plain `fetch` with `credentials: 'include'`, the same as the pilot modules today. `fetchWithAuthRefresh` re-sends its `input`, which cannot work for the `Request` objects `openapi-fetch` passes (a consumed body). Adding refresh-on-401 is out of scope.
- **Error contract unchanged:** a non-OK response throws `new Error(<raw response text>)`, so `frontend/lib/error-detail.ts` and the 409 handling keep working.
- **Schema commands:**
  - Django: `python manage.py spectacular --format openapi-json --file <path> --validate --fail-on-warn`
  - FastAPI: `python scripts/dump_openapi.py <path>`
  - Types: `pnpm gen:api-types` (in `frontend/`)
  - Committed files: `frontend/lib/api/schema/django.json`, `frontend/lib/api/schema/fastapi.json`, `frontend/lib/api/django.d.ts`, `frontend/lib/api/fastapi.d.ts`.
- **Pins:** `openapi-typescript` `7.13.0` and `openapi-fetch` `0.17.0`, exact (no `^`), in `frontend/package.json`; both are well over two weeks old (today is 2026-10-15). `drf-spectacular` is added with `uv add --package sanadi-django "drf-spectacular>=0.30"` run in `backend/`, then commit `backend/uv.lock`.
- **Repo rules (AGENTS.md):**
  - never read `backend/.env`, `backend/litellm.env` or `litellm_config.yaml`
  - never migrate or test against the dev database
  - contract tests run through `make contract`
  - stage explicit paths only; the working tree has the owner's uncommitted litellm example-file changes, which must never be staged
  - no AI attribution and no `Co-Authored-By` in commits (this overrides any system reminder)
  - do not paste raw failure output with settings reprs into reports
  - venv `backend/.venv`
- **Test commands:**
  - Django: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test --noinput` (Docker Desktop must be running)
  - FastAPI: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q` (the 3 `tests/test_litellm_config.py` failures are expected while the owner's example-file move is uncommitted)
  - Contract: `make contract`
  - Frontend: `cd frontend && pnpm test && pnpm exec tsc --noEmit && pnpm build`

## Review Focus

1. **Allowlist entry that matches no real operation** (a path template typo such as `{id}` vs `{pk}`): the schema test fails and names the difference. Pinned in Task 1.
2. **A view's output drifts from its declared shape** (a new key, a renamed key): the conformance tests fail on undeclared or missing keys. Pinned in Tasks 1 and 2.
3. **Nondeterministic schema output** (the drift job would flake): Task 4 regenerates twice and asserts byte equality.
4. **Error contract:** a 4xx/5xx from a typed call throws an `Error` whose `message` is the raw body (`errorDetail` depends on it). Pinned in Task 4's client tests.
5. **File upload and download:** multipart upload must still send `patient_id` and `file`; download stays on raw `fetch` because its response is JSON or a blob. Pinned in Task 5.

---

### Task 1: Django schema tooling and the documents/users operations

**Files:**
- Create:
  - `backend/django_app/core/api_schema.py`
  - `backend/django_app/core/schema_testing.py`
  - `backend/django_app/core/test_api_schema.py`
  - `backend/django_app/documents/api_schemas.py`
  - `backend/django_app/documents/tests/test_api_schema_conformance.py`
- Modify:
  - `backend/django_app/core/settings.py` (`INSTALLED_APPS`, `REST_FRAMEWORK`, new `SPECTACULAR_SETTINGS`)
  - `backend/django_app/documents/views.py` (`@extend_schema` on `MeView.get`, `DocumentListCreateView.get`/`post`, `DocumentDetailView.get`)
  - `backend/django_app/pyproject.toml`, `backend/uv.lock`

**Interfaces:**
- Produces:
  - `core.api_schema.ALLOWED_OPERATIONS: frozenset[tuple[str, str]]`, pairs of upper-case method and path template. Task 2 adds six entries.
  - `core.api_schema.keep_allowlisted(endpoints, **kwargs) -> list`, the spectacular preprocessing hook.
  - `core.schema_testing.assert_conforms(case, serializer_cls, payload, many=False) -> None`, used by Tasks 1 and 2.
  - `documents.api_schemas.MeSerializer`, `DocumentListResponseSerializer`, `DocumentUploadRequestSerializer`.
  - Allowlisted operations after this task:
    - `GET /api/v1/users/me`
    - `GET /api/v1/documents`
    - `POST /api/v1/documents`
    - `GET /api/v1/documents/{pk}`
    - Verify the exact path templates from the generated schema; spectacular may render the UUID parameter as `{pk}` or `{id}`. `test_every_allowlisted_operation_is_in_the_schema` is the arbiter; copy the template it reports.

- [ ] **Step 1: Write the failing tests**

`core/schema_testing.py` (helper, no test cases):

```python
"""Helpers that prove a view's real output matches the serializer declared for its OpenAPI schema."""


def assert_conforms(case, serializer_cls, payload, many: bool = False) -> None:
    items = payload if many else [payload]
    declared = set(serializer_cls().fields)
    for item in items:
        undeclared = set(item) - declared
        case.assertFalse(undeclared, f"keys missing from {serializer_cls.__name__}: {sorted(undeclared)}")
        serializer = serializer_cls(data=item)
        case.assertTrue(serializer.is_valid(), serializer.errors)
```

`core/test_api_schema.py`:

```python
import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase

from core.api_schema import ALLOWED_OPERATIONS

_METHODS = {"get", "post", "put", "patch", "delete"}


def generate_schema() -> dict:
    """Runs the same command the committed file is produced with; any warning or invalid schema raises CommandError."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "schema.json"
        call_command("spectacular", "--format", "openapi-json", "--file", str(out), "--validate", "--fail-on-warn")
        return json.loads(out.read_text(encoding="utf-8"))


class ApiSchemaTests(SimpleTestCase):
    def test_schema_generates_without_warnings(self):
        generate_schema()

    def test_every_allowlisted_operation_is_in_the_schema(self):
        schema = generate_schema()
        present = {
            (method.upper(), path)
            for path, item in schema["paths"].items()
            for method in item
            if method in _METHODS
        }
        self.assertEqual(
            present,
            set(ALLOWED_OPERATIONS),
            f"missing from schema: {sorted(set(ALLOWED_OPERATIONS) - present)}; "
            f"unexpected in schema: {sorted(present - set(ALLOWED_OPERATIONS))}",
        )
```

`documents/tests/test_api_schema_conformance.py` (set-up mirrors `documents/tests/test_upload_async.py`):

```python
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from core.schema_testing import assert_conforms
from documents.api_schemas import DocumentListResponseSerializer, MeSerializer
from documents.models import MedicalDocument
from documents.serializers import MedicalDocumentSerializer
from documents.views import DocumentDetailView, DocumentListCreateView, MeView

User = get_user_model()


class DocumentSchemaConformanceTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="schema-pat", password="x", role="patient")
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="scan.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/scan.pdf",
            processing_status=MedicalDocument.ProcessingStatus.COMPLETED,
            extracted_json={"document_type": "unknown"},
        )
        self.factory = APIRequestFactory()

    def _get(self, view, path, user, **kwargs):
        request = self.factory.get(path)
        force_authenticate(request, user=user)
        return view.as_view()(request, **kwargs)

    def test_me_conforms(self):
        response = self._get(MeView, "/users/me", self.patient)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, MeSerializer, response.data)

    def test_list_conforms(self):
        response = self._get(DocumentListCreateView, f"/documents?patient_id={self.patient.pk}", self.patient)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, DocumentListResponseSerializer, response.data)
        self.assertEqual(response.data["total"], 1)

    def test_detail_conforms(self):
        response = self._get(DocumentDetailView, f"/documents/{self.doc.pk}", self.patient, pk=self.doc.pk)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, MedicalDocumentSerializer, response.data)
```

For `MedicalDocumentSerializer`, every field is read-only, so `is_valid()` passes trivially there; the undeclared-key check inside `assert_conforms` is the meaningful part for that serializer.

- [ ] **Step 2: Run them; confirm they fail**
  - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test core.test_api_schema documents.tests.test_api_schema_conformance --noinput`
  - Expected: errors, `No module named 'core.api_schema'` / `documents.api_schemas` and an unknown `spectacular` command.

- [ ] **Step 3: Install and configure**
  - In `backend/`: `uv add --package sanadi-django "drf-spectacular>=0.30"`.
  - In `core/settings.py`: add `"drf_spectacular"` to `INSTALLED_APPS` (after `"rest_framework"`), add `"DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema"` to `REST_FRAMEWORK`, and add:

```python
SPECTACULAR_SETTINGS = {
    "TITLE": "Sanadi Django API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,  # multipart uploads get their own request component
    "PREPROCESSING_HOOKS": ["core.api_schema.keep_allowlisted"],
}
```

- [ ] **Step 4: Write `core/api_schema.py`**

```python
"""Which Django operations the frontend calls. Only these reach the committed OpenAPI schema."""
from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension

# (METHOD, path template). Add entries when a frontend module is converted to the typed client.
ALLOWED_OPERATIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/users/me"),
        ("GET", "/api/v1/documents"),
        ("POST", "/api/v1/documents"),
        ("GET", "/api/v1/documents/{pk}"),
    }
)


def keep_allowlisted(endpoints, **kwargs):
    # Each endpoint is (path, path_regex, method, callback).
    return [e for e in endpoints if (e[2].upper(), e[0]) in ALLOWED_OPERATIONS]


class JWTCookieAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "core.auth_authenticator.JWTCookieAuthentication"
    name = "cookieAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": settings.SIMPLE_JWT.get("AUTH_COOKIE", "access_token")}
```

- [ ] **Step 5: Write `documents/api_schemas.py`**

These serializers only document shapes; no view uses them at runtime.

```python
from rest_framework import serializers

from .serializers import MedicalDocumentListSerializer


class MeSerializer(serializers.Serializer):
    id = serializers.CharField()
    username = serializers.CharField()
    email = serializers.CharField(allow_blank=True)
    role = serializers.CharField()
    full_name = serializers.CharField()
    profile_picture = serializers.CharField(allow_null=True)
    # Patients only
    age = serializers.IntegerField(required=False, allow_null=True)
    date_of_birth = serializers.CharField(required=False, allow_null=True)
    gender = serializers.CharField(required=False, allow_null=True)
    weight_kg = serializers.FloatField(required=False, allow_null=True)
    height_cm = serializers.FloatField(required=False, allow_null=True)
    hypertension = serializers.BooleanField(required=False, allow_null=True)
    heart_disease = serializers.BooleanField(required=False, allow_null=True)
    smoking_status = serializers.CharField(required=False, allow_null=True)
    hba1c_level = serializers.FloatField(required=False, allow_null=True)
    blood_glucose_level = serializers.FloatField(required=False, allow_null=True)
    diabetes_type = serializers.CharField(required=False, allow_null=True)
    allergies = serializers.ListField(child=serializers.CharField(), required=False, allow_null=True)
    last_glucose = serializers.CharField(required=False, allow_null=True)
    carb_limit_per_meal_g = serializers.IntegerField(required=False)
    # Doctors only
    is_verified = serializers.BooleanField(required=False)


class DocumentListResponseSerializer(serializers.Serializer):
    items = MedicalDocumentListSerializer(many=True)
    total = serializers.IntegerField()


class DocumentUploadRequestSerializer(serializers.Serializer):
    patient_id = serializers.CharField()
    file = serializers.FileField()
```

- [ ] **Step 6: Decorate the views** (`documents/views.py`); behavior unchanged

```python
from drf_spectacular.utils import OpenApiParameter, extend_schema

from .api_schemas import DocumentListResponseSerializer, DocumentUploadRequestSerializer, MeSerializer
```

- `MeView.get`: `@extend_schema(responses=MeSerializer)`.
- `DocumentListCreateView.get`: `@extend_schema(parameters=[OpenApiParameter("patient_id", str, required=True)], responses=DocumentListResponseSerializer)`. Do not declare `page` or `page_size`: the view ignores them.
- `DocumentListCreateView.post`: `@extend_schema(request={"multipart/form-data": DocumentUploadRequestSerializer}, responses={202: MedicalDocumentSerializer})`.
- `DocumentDetailView.get`: `@extend_schema(responses=MedicalDocumentSerializer)`.
- Then run `manage.py spectacular --format openapi-json --file <tmp> --validate --fail-on-warn` by hand. Fix every warning at its source:
  - an unresolved `SerializerMethodField` gets `@extend_schema_field(...)` or a return-type hint
  - a `JSONField` that resolves to an untyped object is acceptable; do not invent a shape for `extracted_json`
- If the generated path for the document id is `{id}`, update `ALLOWED_OPERATIONS` to match.

- [ ] **Step 7: Run the tests; confirm they pass.** Then run the full Django suite (`manage.py test --noinput`). Expected: all green, no new warnings in test output.
- [ ] **Step 8: Commit** — `feat(api): OpenAPI schema for the documents and users operations the frontend calls`. Stage: the new files, `core/settings.py`, `documents/views.py`, `backend/django_app/pyproject.toml`, `backend/uv.lock`.

---

### Task 2: Django schema for the nutrition operations

**Files:**
- Create:
  - `backend/django_app/nutrition/api_schemas.py`
  - `backend/django_app/nutrition/test_api_schema_conformance.py`
- Modify:
  - `backend/django_app/nutrition/views.py` (`@extend_schema` on six view methods)
  - `backend/django_app/core/api_schema.py` (six allowlist entries)

**Interfaces:**
- Consumes: `core.api_schema.ALLOWED_OPERATIONS` and `core.schema_testing.assert_conforms` (Task 1); `nutrition.views._serialize_wellness_plan(plan) -> dict` (existing).
- Produces serializers in `nutrition/api_schemas.py`: `WellnessPlanSerializer`, `GenerateWellnessPlanRequestSerializer`, `RegenerateDayRequestSerializer`, `ItemStatusRequestSerializer`, `ItemStatusResponseSerializer`.
- Allowlisted operations added:
  - `POST /api/v1/nutrition/wellness-plan/generate`
  - `GET /api/v1/nutrition/wellness-plan/current`
  - `GET /api/v1/nutrition/wellness-plan/{pk}`
  - `POST /api/v1/nutrition/wellness-plan/{pk}/regenerate-day`
  - `PATCH /api/v1/nutrition/exercise/{pk}/status`
  - `PATCH /api/v1/nutrition/meal/{pk}/status`

- [ ] **Step 1: Write the failing test** `nutrition/test_api_schema_conformance.py`; fixture style mirrors `nutrition/test_plan_jobs.py`:

```python
from __future__ import annotations

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core.schema_testing import assert_conforms
from nutrition.api_schemas import ItemStatusResponseSerializer, WellnessPlanSerializer
from nutrition.models import ExerciseSession, Meal, WeeklyWellnessPlan
from nutrition.views import _serialize_wellness_plan

User = get_user_model()


class WellnessPlanSchemaConformanceTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="schema-plan-pat", password="x", role="patient")
        self.plan = WeeklyWellnessPlan.objects.create(
            patient=self.patient,
            week_start=date(2026, 10, 12),
            status=WeeklyWellnessPlan.Status.READY,
            generated_at=timezone.now(),
            week_summary={"total_active_days": 3, "fitness_philosophy": "steady"},
        )
        Meal.objects.create(
            wellness_plan=self.plan, day_index=0, meal_type="breakfast", name="Oats", description="d",
            ingredients=["oats"], calories_kcal=300, carbs_g=40, protein_g=10, fat_g=5, sugar_g=3,
            glycemic_index="low", glycemic_load="low", diabetes_rationale="r",
        )
        ExerciseSession.objects.create(
            patient=self.patient, wellness_plan=self.plan, day_index=0, exercise_type="cardio",
            title="Walk", intensity="low", duration_minutes=30, scheduled_for=timezone.now(),
        )

    def test_plan_payload_conforms(self):
        assert_conforms(self, WellnessPlanSerializer, _serialize_wellness_plan(self.plan))

    def test_pending_plan_with_error_conforms(self):
        self.plan.status = WeeklyWellnessPlan.Status.PENDING
        self.plan.generation_error = "AI service temporarily unavailable."
        self.plan.regenerating_day = 2
        self.plan.generated_at = None
        self.plan.save()
        assert_conforms(self, WellnessPlanSerializer, _serialize_wellness_plan(self.plan))

    def test_item_status_response_shape(self):
        assert_conforms(self, ItemStatusResponseSerializer, {"id": 1, "status": "completed"})
```

Also extend `core/test_api_schema.py`'s expectations only through the allowlist change (no edit needed there).

- [ ] **Step 2: Run it; confirm it fails** (`ModuleNotFoundError: nutrition.api_schemas`).

- [ ] **Step 3: Write `nutrition/api_schemas.py`** (documenting only; the field list comes from `_serialize_wellness_plan` and the frontend's `WeeklyWellnessPlan` type)

```python
from rest_framework import serializers

from .models import ExerciseSession, Meal, WeeklyWellnessPlan

_ITEM_STATUS = ExerciseSession.Status.choices


class WellnessExerciseSessionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    exercise_type = serializers.CharField(allow_blank=True)
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    intensity = serializers.ChoiceField(choices=ExerciseSession.Intensity.choices)
    duration_minutes = serializers.IntegerField()
    sets = serializers.IntegerField(allow_null=True)
    reps = serializers.IntegerField(allow_null=True)
    equipment = serializers.ListField(child=serializers.CharField())
    pre_exercise_glucose_check = serializers.BooleanField()
    post_exercise_snack_tip = serializers.CharField(allow_blank=True)
    diabetes_rationale = serializers.CharField(allow_blank=True)
    status = serializers.ChoiceField(choices=_ITEM_STATUS)


class WellnessMealSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    meal_type = serializers.ChoiceField(choices=Meal.MealType.choices)
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    ingredients = serializers.ListField(child=serializers.CharField())
    preparation_time_minutes = serializers.IntegerField()
    calories_kcal = serializers.FloatField()
    carbs_g = serializers.FloatField()
    protein_g = serializers.FloatField()
    fat_g = serializers.FloatField()
    sugar_g = serializers.FloatField()
    glycemic_index = serializers.ChoiceField(choices=Meal.GILevel.choices)
    glycemic_load = serializers.ChoiceField(choices=Meal.GILevel.choices)
    diabetes_rationale = serializers.CharField(allow_blank=True)
    status = serializers.ChoiceField(choices=_ITEM_STATUS)


class WellnessDaySerializer(serializers.Serializer):
    day_index = serializers.IntegerField()
    day_name = serializers.CharField()
    exercise_sessions = WellnessExerciseSessionSerializer(many=True)
    meals = WellnessMealSerializer(many=True)


class WellnessWeekSummarySerializer(serializers.Serializer):
    total_active_days = serializers.IntegerField(required=False)
    total_load_minutes = serializers.FloatField(required=False)
    avg_intensity_score = serializers.FloatField(required=False)
    fitness_philosophy = serializers.CharField(required=False, allow_blank=True)
    avg_daily_calories = serializers.FloatField(required=False)
    avg_daily_carbs_g = serializers.FloatField(required=False)
    avg_daily_protein_g = serializers.FloatField(required=False)
    avg_daily_fat_g = serializers.FloatField(required=False)
    dietary_philosophy = serializers.CharField(required=False, allow_blank=True)


class WellnessPlanSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    week_start = serializers.DateField()
    status = serializers.ChoiceField(choices=WeeklyWellnessPlan.Status.choices)
    generation_error = serializers.CharField(allow_blank=True)
    regenerating_day = serializers.IntegerField(allow_null=True)
    fitness_level = serializers.CharField(allow_blank=True)
    goal = serializers.CharField(allow_blank=True)
    cuisine = serializers.CharField(allow_blank=True)
    generated_at = serializers.DateTimeField(allow_null=True)
    week_summary = WellnessWeekSummarySerializer()
    days = WellnessDaySerializer(many=True)


class GenerateWellnessPlanRequestSerializer(serializers.Serializer):
    cuisine = serializers.CharField(required=False)
    fitness_level = serializers.CharField(required=False)
    goal = serializers.CharField(required=False)
    sessions_per_week = serializers.IntegerField(required=False)
    minutes_per_session = serializers.IntegerField(required=False)
    available_equipment = serializers.ListField(child=serializers.CharField(), required=False)
    injuries_or_limits = serializers.ListField(child=serializers.CharField(), required=False)


class RegenerateDayRequestSerializer(serializers.Serializer):
    day_index = serializers.IntegerField(min_value=0, max_value=6)


class ItemStatusRequestSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=_ITEM_STATUS)


class ItemStatusResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.ChoiceField(choices=_ITEM_STATUS)
```

If a status or enum value in a real payload is not in the model's `choices` (for example legacy rows), widen that field to `CharField` rather than changing data.

- [ ] **Step 4: Decorate the views** (`nutrition/views.py`); no behavior change

  | View method | `@extend_schema` |
  |---|---|
  | `WellnessPlanGenerateView.post` | `request=GenerateWellnessPlanRequestSerializer, responses={202: WellnessPlanSerializer}` |
  | `WellnessPlanCurrentView.get` | `parameters=[OpenApiParameter("patient_id", str, required=False)], responses=WellnessPlanSerializer` |
  | `WellnessPlanDetailView.get` | `responses=WellnessPlanSerializer` |
  | `WellnessPlanRegenerateDayView.post` | `request=RegenerateDayRequestSerializer, responses={202: WellnessPlanSerializer}` |
  | `ExerciseStatusView.patch` | `request=ItemStatusRequestSerializer, responses=ItemStatusResponseSerializer` |
  | `MealStatusView.patch` | `request=ItemStatusRequestSerializer, responses=ItemStatusResponseSerializer` |

- [ ] **Step 5:** add the six entries (Interfaces above) to `ALLOWED_OPERATIONS`; run `manage.py spectacular --format openapi-json --file <tmp> --validate --fail-on-warn` and fix warnings at their source; copy the exact path templates the schema test reports.
- [ ] **Step 6: Run the new conformance tests, `core.test_api_schema`, and the full Django suite.** Expected: all green.
- [ ] **Step 7: Commit** — `feat(api): OpenAPI schema for the nutrition wellness-plan operations`.

---

### Task 3: FastAPI schema dump and route check

**Files:**
- Create:
  - `backend/fastapi_ai/scripts/dump_openapi.py`
  - `backend/fastapi_ai/tests/test_openapi_dump.py`
- Modify: none

**Interfaces:**
- Produces:
  - `python scripts/dump_openapi.py <out-path>` writes `app.openapi()` as JSON with `sort_keys=True`, `indent=2`, trailing newline, UTF-8.
  - `tests/test_openapi_dump.py::FRONTEND_ROUTES: list[tuple[str, str]]`, `(METHOD, path)` pairs of FastAPI routes the frontend calls. It starts empty (the pilots call only Django), and each later module conversion appends its routes.

- [ ] **Step 1: Write the failing test** `tests/test_openapi_dump.py`:

```python
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (METHOD, path) of FastAPI routes the frontend calls; each converted module adds its routes here.
FRONTEND_ROUTES: list[tuple[str, str]] = []


def _dump(tmp_path: Path) -> dict:
    out = tmp_path / "openapi.json"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "dump_openapi.py"), str(out)], check=True, cwd=ROOT)
    return json.loads(out.read_text(encoding="utf-8"))


def test_dump_is_valid_openapi_and_deterministic(tmp_path):
    first = _dump(tmp_path)
    assert first["openapi"].startswith("3.")
    assert first["paths"]
    again = tmp_path / "again.json"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "dump_openapi.py"), str(again)], check=True, cwd=ROOT)
    assert again.read_text(encoding="utf-8") == (tmp_path / "openapi.json").read_text(encoding="utf-8")


def test_routes_used_by_the_frontend_declare_a_response_model(tmp_path):
    schema = _dump(tmp_path)
    for method, path in FRONTEND_ROUTES:
        operation = schema["paths"][path][method.lower()]
        content = operation["responses"].get("200", {}).get("content", {}).get("application/json", {})
        assert content.get("schema") not in (None, {}), f"{method} {path} has no response_model"
```

- [ ] **Step 2: Run it; confirm it fails** (`scripts/dump_openapi.py` missing). `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_openapi_dump.py -q`
- [ ] **Step 3: Write `scripts/dump_openapi.py`**

```python
"""Writes the FastAPI OpenAPI schema to a file. Imports the app without starting its lifespan hook."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import app  # noqa: E402  (importing main registers routers; models load lazily)


def main(out: str) -> None:
    Path(out).write_text(json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
```

If importing `main` needs environment variables or reads files, set only the minimum in the script (CI already provides `JWT_SHARED_SECRET` and `INTERNAL_API_KEY`) and report what you set. If importing `main` is genuinely unsafe in a clean CI environment, stop and report; the fallback in the spec is to run the dump inside the `fastapi` CI job.
- [ ] **Step 4: Run the tests; confirm they pass.** Then the full FastAPI suite (3 known `test_litellm_config.py` failures expected; confirm nothing else fails).
- [ ] **Step 5: Commit** — `feat(api): dump the FastAPI OpenAPI schema; check frontend routes declare a response model`.

---

### Task 4: Frontend tooling, typed client, Make target and the CI drift job

**Files:**
- Create:
  - `frontend/lib/api/client.ts`
  - `frontend/lib/api/client.test.ts`
  - generated and committed: `frontend/lib/api/schema/django.json`, `frontend/lib/api/schema/fastapi.json`, `frontend/lib/api/django.d.ts`, `frontend/lib/api/fastapi.d.ts`
- Modify:
  - `frontend/package.json` (two exact-pinned dev dependencies; script `gen:api-types`), `frontend/pnpm-lock.yaml`
  - `Makefile` (`api-schema` target; `.PHONY`)
  - `.github/workflows/ci.yml` (new `api-schema` job)
  - `AGENTS.md` (commands table row and one architecture rule)
  - `backend/ARCHITECTURE.md` (a short "API contracts" section)

**Interfaces:**
- Consumes: the two Django allowlisted schemas (Tasks 1 and 2) and the dump script (Task 3).
- Produces in `frontend/lib/api/client.ts`:
  - `createDjangoClient(opts?: { baseUrl?: string; fetch?: typeof fetch })`, an `openapi-fetch` client typed with Django's `paths`, with `credentials: 'include'` and JSON headers
  - `createFastapiClient(opts?)`, the same for FastAPI
  - `djangoApi` and `fastapiApi`, the default instances
  - `unwrap<T>(result: Promise<{ data?: T; response: Response }>): Promise<T>`, which returns `data` (it throws if absent)
  - the raw-text error contract (see Step 3)
- Make target `api-schema`; npm script `gen:api-types`.

- [ ] **Step 1: Install and wire the generators**
  - `cd frontend && pnpm add -D --save-exact openapi-typescript@7.13.0 openapi-fetch@0.17.0`.
  - Add the script `"gen:api-types": "openapi-typescript lib/api/schema/django.json -o lib/api/django.d.ts && openapi-typescript lib/api/schema/fastapi.json -o lib/api/fastapi.d.ts"`.
  - Makefile target:

```make
api-schema:
	cd backend/django_app && ../.venv/Scripts/python.exe manage.py spectacular --format openapi-json --file ../../frontend/lib/api/schema/django.json --validate --fail-on-warn
	cd backend/fastapi_ai && ../.venv/Scripts/python.exe scripts/dump_openapi.py ../../frontend/lib/api/schema/fastapi.json
	cd frontend && pnpm gen:api-types
```

  - Create `frontend/lib/api/schema/`, then run `make api-schema` (Git Bash, Docker not required). Commit-ready outputs: the four generated files.
- [ ] **Step 2: Determinism check.** Run `make api-schema` a second time and confirm `git status` shows no change to `frontend/lib/api`. If the Django JSON reorders, add normalisation (re-dump with `sort_keys=True`) inside the Make target and mirror it in CI.
- [ ] **Step 3: Write the failing client tests** `frontend/lib/api/client.test.ts` (uses a real allowlisted path; adjust the path template to what `django.d.ts` contains):

```ts
import { describe, expect, it, vi } from 'vitest'
import { createDjangoClient, unwrap } from './client'

function mockFetch(response: Response) {
  const fn = vi.fn(async (_input: Request | string | URL, _init?: RequestInit) => response)
  return fn as unknown as typeof fetch & typeof fn
}

describe('typed Django client', () => {
  it('builds the URL, sends credentials and parses JSON', async () => {
    const fetchMock = mockFetch(
      new Response(JSON.stringify({ id: '1', username: 'u', email: '', role: 'patient', full_name: 'U', profile_picture: null }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const api = createDjangoClient({ baseUrl: 'http://api.test', fetch: fetchMock })
    const me = await unwrap(api.GET('/api/v1/users/me'))
    expect(me.role).toBe('patient')
    const request = fetchMock.mock.calls[0][0] as Request
    expect(request.url).toBe('http://api.test/api/v1/users/me')
    expect(request.credentials).toBe('include')
  })

  it('throws an Error whose message is the raw response body on a non-OK response', async () => {
    const body = JSON.stringify({ detail: 'A day is already being regenerated.' })
    const fetchMock = mockFetch(new Response(body, { status: 409, headers: { 'Content-Type': 'application/json' } }))
    const api = createDjangoClient({ baseUrl: 'http://api.test', fetch: fetchMock })
    await expect(unwrap(api.GET('/api/v1/users/me'))).rejects.toThrow(body)
  })

  it('throws the raw text for a non-JSON error body too', async () => {
    const fetchMock = mockFetch(new Response('Bad gateway', { status: 502 }))
    const api = createDjangoClient({ baseUrl: 'http://api.test', fetch: fetchMock })
    await expect(unwrap(api.GET('/api/v1/users/me'))).rejects.toThrow('Bad gateway')
  })
})
```

- [ ] **Step 4: Run `pnpm test`; confirm the new tests fail** (`./client` missing).
- [ ] **Step 5: Implement `client.ts`**
  - Build with `createClient<paths>({ baseUrl, fetch, credentials: 'include', headers: { 'Content-Type': 'application/json' } })` for Django (types from `./django`) and FastAPI (types from `./fastapi`).
  - Default base URL: reuse the logic the modules use (`NEXT_PUBLIC_API_URL`, else `''` in the browser, else `http://localhost:8000`); for FastAPI use `getApiUrls().fastapi` from `@/lib/auth`.
  - Register an `openapi-fetch` middleware whose `onResponse` throws `new Error(await response.clone().text())` when `!response.ok`, so the error contract is exactly the raw body. If the installed `openapi-fetch` version offers no way for middleware to throw, use `unwrap` to throw the re-serialised error instead and say so in the report.
  - `unwrap(promise)` awaits the result and returns `data`, throwing if it is `undefined`.
  - Do not use `fetchWithAuthRefresh` (see Global Constraints).
  - Check the exact `openapi-fetch` 0.17 API against the installed package's types where this plan's snippets differ; the tests are the specification.
- [ ] **Step 6: Run `pnpm test && pnpm exec tsc --noEmit && pnpm build`.** Expected: green.
- [ ] **Step 7: CI job.** Add to `.github/workflows/ci.yml`:

```yaml
  api-schema:
    runs-on: ubuntu-latest
    env:
      DJANGO_SECRET_KEY: ci-only
      JWT_SHARED_SECRET: ci-only
      INTERNAL_API_KEY: ci-only
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v10.2.0
        with:
          version: "0.9.17"
          python-version: "3.12"
          enable-cache: true
      - uses: pnpm/action-setup@v4
        with:
          version: 9
      - uses: actions/setup-node@v4
        with:
          node-version: 22
          cache: pnpm
          cache-dependency-path: frontend/pnpm-lock.yaml
      - run: uv sync --frozen --all-packages --group dev
        working-directory: backend
      - run: echo "$GITHUB_WORKSPACE/backend/.venv/bin" >> "$GITHUB_PATH"
      - run: pnpm install --frozen-lockfile
        working-directory: frontend
      - run: python manage.py spectacular --format openapi-json --file ../../frontend/lib/api/schema/django.json --validate --fail-on-warn
        working-directory: backend/django_app
      - run: python scripts/dump_openapi.py ../../frontend/lib/api/schema/fastapi.json
        working-directory: backend/fastapi_ai
      - run: pnpm gen:api-types
        working-directory: frontend
      - run: git diff --exit-code frontend/lib/api
```

  Run `actionlint` locally if installed; CI runs it in the `deploy` job. Also confirm the CI job installs `torch` only as the lock dictates (the same `--all-packages` sync the `contract` job uses).
- [ ] **Step 8: Docs.** `AGENTS.md`: add a commands row `Regenerate API schemas and types | make api-schema` and one architecture bullet: "**API contracts:** the frontend's types come from `frontend/lib/api/schema/*.json`, generated by `make api-schema`. Django exposes only the operations in `core/api_schema.py` `ALLOWED_OPERATIONS`; add an entry (plus a declared serializer) when a frontend module starts calling a new Django endpoint. CI fails if the committed schemas or types are stale." `backend/ARCHITECTURE.md`: a short "API contracts" section with the same facts and the conformance-test pattern.
- [ ] **Step 9: Commit** — `feat(frontend): typed API client, generated schemas and types, CI drift check`.

---

### Task 5: Convert `documents-api`

**Files:**
- Modify: `frontend/lib/documents-api.ts`
- Test: `frontend/lib/documents-api.test.ts` (create)

**Interfaces:**
- Consumes: `djangoApi`, `unwrap` (Task 4); generated `components['schemas']` names for the document operations (read them from `django.d.ts`).
- Produces: the same exported function names and signatures as today: `fetchCurrentUser`, `listDocuments(patientId, page?, pageSize?)`, `uploadDocument(patientId, file)`, `getDocument(id)`, `requestDocumentDownload(docId)`; plus the exported types `MedicalDocumentRow`, `ExtractedDocument`, `MedicationExtractionRow`, `MedicationVerification`, `DocumentDownloadResult`, which call sites import. `MedicalDocumentRow` becomes an alias of the generated schema type, narrowed only where a hand-written refinement is genuinely needed (for example `extracted_json` as `ExtractedDocument | null`).

- [ ] **Step 1: Write the failing tests** `documents-api.test.ts`: mock `globalThis.fetch` and assert:
  - `getDocument('abc')` requests `GET /api/v1/documents/abc` and returns the parsed body
  - `listDocuments('7')` requests `GET /api/v1/documents?patient_id=7` and does not send `page` or `page_size` (the backend ignores them; this is a deliberate, behavior-neutral drop)
  - `uploadDocument('7', file)` sends a `multipart/form-data` body containing `patient_id` and `file`, and returns the 202 body
  - a 409 on upload rejects with the raw body text
  - `requestDocumentDownload` still resolves `{kind:'url'}` for a JSON `{url}` response and `{kind:'blob'}` with the parsed filename for a `Content-Disposition` response (existing behavior; the function stays on raw `fetch`)
- [ ] **Step 2: Run them; confirm they fail on the new URL/query expectations** (the old code sends `page` and `page_size`).
- [ ] **Step 3: Convert.**
  - `fetchCurrentUser`, `listDocuments`, `getDocument` use `djangoApi.GET(...)` with `unwrap`.
  - `uploadDocument` uses `djangoApi.POST('/api/v1/documents', { body: { patient_id, file }, bodySerializer: toFormData })`, where `toFormData` builds a `FormData`. If `openapi-fetch` cannot send multipart with the generated request type, keep the raw `fetch` for upload, add a one-line comment saying why, and list it in the report as an accepted exception.
  - `requestDocumentDownload` stays on raw `fetch`, with a comment (its response is JSON or a blob).
  - Delete the module's local `base` and `apiPrefix` helpers only if nothing else in the file still uses them.
  - Replace the hand-written `MedicalDocumentRow` interface with an alias of the generated type; keep `ExtractedDocument`, `MedicationVerification`, `MedicationExtractionRow` (they describe `extracted_json`, which the schema leaves untyped).
- [ ] **Step 4: Check call sites.** `pnpm exec tsc --noEmit` must stay clean; fix call sites that relied on `MedicalDocumentRow.processing_status: string` only by narrowing, never by loosening the generated type.
- [ ] **Step 5: Run `pnpm test && pnpm exec tsc --noEmit && pnpm build`, then `make api-schema` and confirm `git status` is clean.**
- [ ] **Step 6: Commit** — `refactor(frontend): documents-api uses the generated API types and typed client`.

---

### Task 6: Convert `wellness-api` and record the recipe

**Files:**
- Modify: `frontend/lib/wellness-api.ts`
- Test: `frontend/lib/wellness-api.test.ts` (create)
- Modify: `docs/superpowers/specs/2026-10-15-typed-api-contracts-design.md` (a "Conversion recipe" section; the file is not rewritten)

**Interfaces:**
- Consumes: `djangoApi`, `unwrap` (Task 4); the nutrition operations (Task 2).
- Produces: unchanged exports: `generateWellnessPlan`, `getWellnessPlan`, `getWellnessPlanById`, `regenerateWellnessDay`, `updateExerciseStatus`, `updateMealStatus`, and the types `WeeklyWellnessPlan`, `WellnessDay`, `WellnessMealItem`, `WellnessExerciseSession`, `WellnessWeekSummary`, `GenerateWellnessPlanOptions`, `ItemStatus` and the union types used by call sites.

- [ ] **Step 1: Write the failing tests** `wellness-api.test.ts` (mock `globalThis.fetch`):
  - `generateWellnessPlan({cuisine:'maghreb'})` posts JSON to `/api/v1/nutrition/wellness-plan/generate`
  - `getWellnessPlanById(5)` requests `/api/v1/nutrition/wellness-plan/5`
  - `getWellnessPlan('7')` requests `/api/v1/nutrition/wellness-plan/current?patient_id=7`, and resolves `null` when the response is a 404 (existing behavior)
  - `regenerateWellnessDay(5, 2)` posts `{day_index: 2}` to `.../5/regenerate-day`, and a 409 rejects with the raw body text (the planner shows its `detail`)
  - `updateMealStatus(3, 'completed')` and `updateExerciseStatus(4, 'skipped')` send PATCH with `{status}`
- [ ] **Step 2: Run; confirm they fail** where the typed client changes the URL or body shape (or pass trivially, in which case keep them as the regression net and say so in the report).
- [ ] **Step 3: Convert.** Replace the local `base`, `apiPrefix`, `getJson`, `postJson` and `patchJson` with `djangoApi` calls plus `unwrap`; replace the hand-written plan, day, meal and exercise interfaces with aliases of the generated schema types. Keep `ItemStatus` and the other literal unions only where the generated enum types do not cover them; `getWellnessPlan` keeps its `try/catch` returning `null`.
- [ ] **Step 4: Check call sites** (`wellness-planner-tab-content.tsx` and the rest): `tsc` clean without loosening types; the 409 path still shows the backend's `detail` through `errorDetail`.
- [ ] **Step 5: Run `pnpm test && pnpm exec tsc --noEmit && pnpm build`, then `make api-schema` and confirm `git status` is clean.**
- [ ] **Step 6: Record the recipe** in the spec: a short numbered list (add the allowlist entry and declared serializer, add a conformance test, run `make api-schema`, convert the module, delete its local fetch helpers, add its FastAPI routes to `FRONTEND_ROUTES`) plus the remaining module order from the spec (`medications`, `monitoring`, `dashboard`, `nutrition`, `carecircle`, `clinical`, `screening`, `psychology`).
- [ ] **Step 7: Commit** — `refactor(frontend): wellness-api uses the generated API types and typed client; document the conversion recipe`.

---

Docs for the whole plan (`AGENTS.md`, `backend/ARCHITECTURE.md`) land in Task 4; Task 6 adds the recipe to the spec. Each later task updates `ALLOWED_OPERATIONS` or `FRONTEND_ROUTES` only for the operations its module calls.
