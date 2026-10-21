from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from kombu.exceptions import OperationalError
from rest_framework.test import APIRequestFactory, force_authenticate

from core.ai_tasks import enqueue_after_commit, is_transient
from nutrition.models import ExerciseSession, Meal, WeeklyWellnessPlan
from nutrition.views import ExerciseStatusView, MealStatusView

User = get_user_model()


def _status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://ai.test/agent/coordinate")
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(code, request=req))


class IsTransientTests(TestCase):
    def test_is_transient_classes(self) -> None:
        req = httpx.Request("POST", "http://ai.test/")
        self.assertTrue(is_transient(httpx.ReadTimeout("t", request=req)))
        self.assertTrue(is_transient(httpx.ConnectError("c", request=req)))
        self.assertTrue(is_transient(_status_error(502)))
        self.assertTrue(is_transient(_status_error(503)))
        self.assertFalse(is_transient(_status_error(400)))
        self.assertFalse(is_transient(_status_error(500)))
        self.assertFalse(is_transient(ValueError("x")))


class NutritionSkipEnqueueTests(TestCase):
    """Skipping a meal or exercise session no longer triggers care coordination."""

    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="skipper", password="test", role="patient")
        self.factory = APIRequestFactory()

    def _patch(self, view, pk: int, new_status: str):
        request = self.factory.patch("/x", {"status": new_status}, format="json")
        force_authenticate(request, user=self.patient)
        return view.as_view()(request, pk=pk)

    def test_skip_enqueues_nothing(self) -> None:
        session = ExerciseSession.objects.create(
            patient=self.patient, title="Walk", intensity="low", duration_minutes=20,
            scheduled_for=timezone.now() + timedelta(days=1),
        )
        plan = WeeklyWellnessPlan.objects.create(patient=self.patient, week_start=timezone.now().date())
        meal = Meal.objects.create(
            wellness_plan=plan, day_index=0, meal_type="lunch", name="Salad", description="d",
            calories_kcal=1, carbs_g=1, protein_g=1, fat_g=1, sugar_g=1,
            glycemic_index="low", glycemic_load="low", diabetes_rationale="r",
        )
        with patch("core.ai_tasks.transaction.on_commit") as on_commit:
            self.assertEqual(self._patch(ExerciseStatusView, session.pk, "skipped").status_code, 200)
            self.assertEqual(self._patch(MealStatusView, meal.pk, "skipped").status_code, 200)
        on_commit.assert_not_called()


class EnqueueAfterCommitTests(TestCase):
    def test_delays_only_after_commit(self) -> None:
        task = MagicMock()
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            enqueue_after_commit(task, 1, key="v")
            task.delay.assert_not_called()
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()
        task.delay.assert_called_once_with(1, key="v")

    def test_swallows_and_logs_a_broker_error(self) -> None:
        task = MagicMock()
        task.name = "x.y"
        task.delay.side_effect = OperationalError("redis down")
        with self.assertLogs("core.ai_tasks", level="ERROR") as logs, self.captureOnCommitCallbacks(execute=True):
            enqueue_after_commit(task, 1)
        self.assertIn("could not enqueue x.y", logs.output[0])
