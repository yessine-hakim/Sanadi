from __future__ import annotations

from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from consent.testing import grant_all
from core.schema_testing import assert_conforms
from nutrition.api_schemas import ItemStatusResponseSerializer, WellnessPlanSerializer
from nutrition.models import ExerciseSession, Meal, WeeklyWellnessPlan
from nutrition.views import (
    ExerciseStatusView,
    MealStatusView,
    WellnessPlanCurrentView,
    WellnessPlanDetailView,
    WellnessPlanGenerateView,
    WellnessPlanRegenerateDayView,
    _serialize_wellness_plan,
)

User = get_user_model()


class WellnessPlanSchemaConformanceTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="schema-plan-pat", password="x", role="patient")
        grant_all(self.patient)
        self.plan = WeeklyWellnessPlan.objects.create(
            patient=self.patient,
            week_start=date(2026, 10, 12),
            status=WeeklyWellnessPlan.Status.READY,
            generated_at=timezone.now(),
            week_summary={"total_active_days": 3, "fitness_philosophy": "steady"},
        )
        self.meal = self._meal(0, "breakfast", "Oats")
        self.session = self._session(0, "Walk")
        self.factory = APIRequestFactory()

    def _meal(self, day_index, meal_type, name):
        return Meal.objects.create(
            wellness_plan=self.plan, day_index=day_index, meal_type=meal_type, name=name, description="d",
            ingredients=["oats"], calories_kcal=300, carbs_g=40, protein_g=10, fat_g=5, sugar_g=3,
            glycemic_index="low", glycemic_load="low", diabetes_rationale="r",
        )

    def _session(self, day_index, title):
        return ExerciseSession.objects.create(
            patient=self.patient, wellness_plan=self.plan, day_index=day_index, exercise_type="cardio",
            title=title, intensity="low", duration_minutes=30, scheduled_for=timezone.now(),
            sets=3, reps=10, equipment=["mat"],
        )

    def _call(self, view, method, path, data=None, **kwargs):
        request = getattr(self.factory, method)(path, data, format="json") if data is not None else getattr(
            self.factory, method
        )(path)
        force_authenticate(request, user=self.patient)
        return view.as_view()(request, **kwargs)

    def test_plan_payload_conforms(self):
        assert_conforms(self, WellnessPlanSerializer, _serialize_wellness_plan(self.plan))

    def test_pending_plan_with_error_conforms(self):
        self.plan.status = WeeklyWellnessPlan.Status.PENDING
        self.plan.generation_error = "AI service temporarily unavailable."
        self.plan.regenerating_day = 2
        self.plan.generated_at = None
        self.plan.save()
        assert_conforms(self, WellnessPlanSerializer, _serialize_wellness_plan(self.plan))

    def test_day_with_several_meals_and_sessions_conforms(self):
        for meal_type in ("lunch", "dinner", "snack", "pre_workout_snack", "post_workout_snack"):
            self._meal(0, meal_type, meal_type)
        self._session(0, "Stretch")
        payload = _serialize_wellness_plan(self.plan)
        self.assertEqual(len(payload["days"][0]["meals"]), 6)
        self.assertEqual(len(payload["days"][0]["exercise_sessions"]), 2)
        assert_conforms(self, WellnessPlanSerializer, payload)

    def test_empty_week_summary_conforms(self):
        self.plan.week_summary = {}
        self.plan.save()
        assert_conforms(self, WellnessPlanSerializer, _serialize_wellness_plan(self.plan))

    def test_real_current_view_conforms(self):
        response = self._call(WellnessPlanCurrentView, "get", "/wellness-plan/current")
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, WellnessPlanSerializer, response.data)

    def test_real_detail_view_conforms(self):
        response = self._call(WellnessPlanDetailView, "get", f"/wellness-plan/{self.plan.pk}", pk=self.plan.pk)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, WellnessPlanSerializer, response.data)

    @patch("nutrition.views.enqueue_after_commit")
    def test_real_generate_view_conforms(self, _enqueue):
        self.plan.delete()
        response = self._call(WellnessPlanGenerateView, "post", "/wellness-plan/generate", {})
        self.assertEqual(response.status_code, 202)
        assert_conforms(self, WellnessPlanSerializer, response.data)

    @patch("nutrition.views.enqueue_after_commit")
    def test_real_regenerate_day_view_conforms(self, _enqueue):
        response = self._call(
            WellnessPlanRegenerateDayView, "post", f"/wellness-plan/{self.plan.pk}/regenerate-day",
            {"day_index": 0}, pk=self.plan.pk,
        )
        self.assertEqual(response.status_code, 202)
        assert_conforms(self, WellnessPlanSerializer, response.data)

    def test_item_status_response_shape(self):
        assert_conforms(self, ItemStatusResponseSerializer, {"id": 1, "status": "completed"})

    @patch("nutrition.views.enqueue_after_commit")
    def test_real_status_views_conform(self, _enqueue):
        for new_status in ("completed", "skipped", "planned"):
            for view, kind, item in ((ExerciseStatusView, "exercise", self.session), (MealStatusView, "meal", self.meal)):
                response = self._call(view, "patch", f"/{kind}/{item.pk}/status", {"status": new_status}, pk=item.pk)
                self.assertEqual(response.status_code, 200)
                assert_conforms(self, ItemStatusResponseSerializer, response.data)
