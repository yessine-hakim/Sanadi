from __future__ import annotations

from datetime import date
from unittest.mock import Mock, patch

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from nutrition.models import Meal, WeeklyWellnessPlan
from nutrition.tasks import generate_plan, regenerate_day
from nutrition.views import WellnessPlanGenerateView, WellnessPlanRegenerateDayView

User = get_user_model()

_PLAN = {
    "week_summary": {"note": "ok"},
    "days": [
        {
            "day_index": 2,
            "meals": [{"meal_type": "lunch", "name": "Salad"}],
            "exercise_sessions": [],
        }
    ],
}


def _ok_response() -> Mock:
    response = Mock()
    response.json.return_value = _PLAN
    response.raise_for_status.return_value = None
    return response


def _status_error(code: int, **kw) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://ai.test/wellness/weekly-plan/generate")
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(code, request=req, **kw))


def _failing(code: int, **kw) -> Mock:
    response = Mock()
    response.raise_for_status.side_effect = _status_error(code, **kw)
    return response


@override_settings(AI_SERVICE_URL="http://ai.test")
class PlanJobTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="plan-job-pat", password="x", role="patient")
        self.factory = APIRequestFactory()

    def _generate(self):
        request = self.factory.post("/wellness-plan/generate", {}, format="json")
        force_authenticate(request, user=self.patient)
        return WellnessPlanGenerateView.as_view()(request)

    def _regenerate(self, plan, day_index=2):
        request = self.factory.post(f"/wellness-plan/{plan.pk}/regenerate-day", {"day_index": day_index}, format="json")
        force_authenticate(request, user=self.patient)
        return WellnessPlanRegenerateDayView.as_view()(request, pk=plan.pk)

    def _pending_plan(self) -> WeeklyWellnessPlan:
        return WeeklyWellnessPlan.objects.create(
            patient=self.patient,
            week_start=date(2026, 10, 12),
            status=WeeklyWellnessPlan.Status.PENDING,
            clinical_snapshot={"week_start": "2026-10-12", "goal": "maintenance"},
        )

    def _ready_plan(self, regenerating_day=None) -> WeeklyWellnessPlan:
        return WeeklyWellnessPlan.objects.create(
            patient=self.patient,
            week_start=date(2026, 10, 12),
            status=WeeklyWellnessPlan.Status.READY,
            clinical_snapshot={"week_start": "2026-10-12", "goal": "maintenance"},
            regenerating_day=regenerating_day,
        )

    # ── generate view ──────────────────────────────────────────────────────────

    def test_generate_returns_202_pending_and_enqueues_on_commit(self) -> None:
        with patch.object(generate_plan, "delay") as delay, self.captureOnCommitCallbacks(execute=False) as callbacks:
            response = self._generate()
            delay.assert_not_called()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data["status"], "pending")
        self.assertEqual(len(callbacks), 1)
        with patch.object(generate_plan, "delay") as delay:
            callbacks[0]()
        delay.assert_called_once_with(response.data["id"])

    def test_second_generate_returns_same_pending_plan(self) -> None:
        with patch.object(generate_plan, "delay") as delay, self.captureOnCommitCallbacks(execute=True):
            first = self._generate()
            second = self._generate()
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(WeeklyWellnessPlan.objects.filter(patient=self.patient).count(), 1)
        delay.assert_called_once_with(first.data["id"])

    # ── generate task ──────────────────────────────────────────────────────────

    def test_generate_task_marks_ready(self) -> None:
        plan = self._pending_plan()
        with patch("nutrition.tasks.httpx.post", return_value=_ok_response()) as post:
            generate_plan.delay(plan.id)
        plan.refresh_from_db()
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.READY)
        self.assertEqual(plan.generation_error, "")
        self.assertEqual(Meal.objects.filter(wellness_plan=plan, day_index=2).count(), 1)
        self.assertEqual(post.call_args.kwargs["timeout"], 600)
        self.assertEqual(post.call_args.kwargs["json"], plan.clinical_snapshot)

    def test_generate_task_twice_is_noop(self) -> None:
        plan = self._pending_plan()
        with patch("nutrition.tasks.httpx.post", return_value=_ok_response()) as post:
            generate_plan.delay(plan.id)
            generate_plan.delay(plan.id)
        self.assertEqual(post.call_count, 1)

    def test_generate_permanent_error_fails_with_reason(self) -> None:
        plan = self._pending_plan()
        with patch("nutrition.tasks.httpx.post", return_value=_failing(422)):
            generate_plan.delay(plan.id)
        plan.refresh_from_db()
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.FAILED)
        self.assertTrue(plan.generation_error)
        self.assertNotIn("Traceback", plan.generation_error)

    # ── regenerate view ────────────────────────────────────────────────────────

    def test_regenerate_day_202_sets_flag(self) -> None:
        plan = self._ready_plan()
        with patch.object(regenerate_day, "delay") as delay, self.captureOnCommitCallbacks(execute=True):
            response = self._regenerate(plan, 2)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data["regenerating_day"], 2)
        plan.refresh_from_db()
        self.assertEqual(plan.regenerating_day, 2)
        delay.assert_called_once_with(plan.id, 2)

    def test_regenerate_day_conflict_409(self) -> None:
        plan = self._ready_plan(regenerating_day=1)
        with patch.object(regenerate_day, "delay") as delay, self.captureOnCommitCallbacks(execute=True):
            response = self._regenerate(plan, 2)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["detail"], "A day is already being regenerated.")
        delay.assert_not_called()
        plan.refresh_from_db()
        self.assertEqual(plan.regenerating_day, 1)

    # ── regenerate task ────────────────────────────────────────────────────────

    def test_regenerate_task_clears_flag(self) -> None:
        plan = self._ready_plan(regenerating_day=2)
        with patch("nutrition.tasks.httpx.post", return_value=_ok_response()) as post:
            regenerate_day.delay(plan.id, 2)
        plan.refresh_from_db()
        self.assertIsNone(plan.regenerating_day)
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.READY)
        self.assertEqual(Meal.objects.filter(wellness_plan=plan, day_index=2).count(), 1)
        self.assertEqual(post.call_args.kwargs["timeout"], 180)
        self.assertEqual(post.call_args.kwargs["json"]["day_index"], 2)

    def test_regenerate_task_skips_when_flag_differs(self) -> None:
        plan = self._ready_plan(regenerating_day=3)
        with patch("nutrition.tasks.httpx.post", return_value=_ok_response()) as post:
            regenerate_day.delay(plan.id, 2)
        post.assert_not_called()
        plan.refresh_from_db()
        self.assertEqual(plan.regenerating_day, 3)

    def test_regenerate_failure_clears_flag_keeps_plan_ready(self) -> None:
        plan = self._ready_plan(regenerating_day=2)
        with patch("nutrition.tasks.httpx.post", return_value=_failing(429, json={"detail": "Daily AI usage limit reached. Try again tomorrow."})):
            regenerate_day.delay(plan.id, 2)
        plan.refresh_from_db()
        self.assertIsNone(plan.regenerating_day)
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.READY)
        self.assertEqual(plan.generation_error, "Daily AI usage limit reached. Try again tomorrow.")
