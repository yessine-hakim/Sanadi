from __future__ import annotations

from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

import httpx
from celery.schedules import crontab
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from kombu.exceptions import OperationalError
from rest_framework.test import APIRequestFactory, force_authenticate

from core.ai_tasks import enqueue_after_commit, is_transient
from monitoring.tasks import coordinate_all, coordinate_patient
from nutrition.models import ExerciseSession, Meal, WeeklyWellnessPlan
from nutrition.views import ExerciseStatusView, MealStatusView

User = get_user_model()


def _status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://ai.test/agent/coordinate")
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(code, request=req))


def _ok(payload: dict | None = None) -> httpx.Response:
    return httpx.Response(
        200, json=payload or {}, request=httpx.Request("POST", "http://ai.test/agent/coordinate")
    )


@override_settings(INTERNAL_API_KEY="k", AI_SERVICE_URL="http://ai.test")
class CoordinationTaskTests(TestCase):
    def test_coordinate_patient_posts_trigger(self) -> None:
        with patch("monitoring.tasks.httpx.post", return_value=_ok()) as post:
            coordinate_patient.delay(7, "nutrition_skip")
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "http://ai.test/agent/coordinate")
        self.assertEqual(post.call_args.kwargs["json"], {"patient_id": 7, "trigger": "nutrition_skip"})
        self.assertEqual(post.call_args.kwargs["headers"], {"X-Internal-Key": "k"})
        self.assertEqual(post.call_args.kwargs["timeout"], 120.0)

    def test_transient_error_retries_then_gives_up(self) -> None:
        with (
            patch("monitoring.tasks.httpx.post", side_effect=httpx.ConnectTimeout("slow")) as post,
            patch("core.ai_tasks.random.uniform", return_value=0),
            self.assertLogs("monitoring.tasks", level="WARNING") as logs,
        ):
            coordinate_patient.delay(7, "nutrition_skip")
        self.assertEqual(post.call_count, 4)  # 1 try + 3 retries
        self.assertEqual(len(logs.records), 1)  # fail() ran once, at exhaustion
        self.assertIn("AI service temporarily unavailable.", logs.output[0])
        self.assertNotIn("Traceback", logs.output[0])

    def test_transient_error_then_success_stops_retrying(self) -> None:
        with (
            patch("monitoring.tasks.httpx.post", side_effect=[httpx.ConnectError("x"), _ok()]) as post,
            patch("core.ai_tasks.random.uniform", return_value=0),
        ):
            coordinate_patient.delay(7, "nutrition_skip")
        self.assertEqual(post.call_count, 2)

    def test_permanent_error_does_not_retry(self) -> None:
        bad = MagicMock()
        bad.raise_for_status.side_effect = _status_error(400)
        with (
            patch("monitoring.tasks.httpx.post", return_value=bad) as post,
            self.assertLogs("monitoring.tasks", level="WARNING") as logs,
        ):
            coordinate_patient.delay(7, "nutrition_skip")
        self.assertEqual(post.call_count, 1)
        self.assertIn("HTTP 400", logs.output[0])

    def test_503_response_is_retried(self) -> None:
        bad = MagicMock()
        bad.raise_for_status.side_effect = _status_error(503)
        with (
            patch("monitoring.tasks.httpx.post", return_value=bad) as post,
            patch("core.ai_tasks.random.uniform", return_value=0),
            self.assertLogs("monitoring.tasks", level="WARNING"),
        ):
            coordinate_patient.delay(7, "nutrition_skip")
        self.assertEqual(post.call_count, 4)

    def test_coordinate_all_posts_trigger(self) -> None:
        with patch("monitoring.tasks.httpx.post", return_value=_ok({"patients_processed": 2})) as post:
            coordinate_all.delay("manual")
        self.assertEqual(post.call_args.args[0], "http://ai.test/agent/coordinate/all")
        self.assertEqual(post.call_args.kwargs["json"], {"trigger": "manual"})

    def test_read_timeout_is_not_retried_on_either_task(self) -> None:
        req = httpx.Request("POST", "http://ai.test/agent/coordinate")
        for run in (lambda: coordinate_patient.delay(7, "nutrition_skip"), lambda: coordinate_all.delay("cron")):
            with (
                patch("monitoring.tasks.httpx.post", side_effect=httpx.ReadTimeout("slow", request=req)) as post,
                self.assertLogs("monitoring.tasks", level="WARNING") as logs,
            ):
                run()
            self.assertEqual(post.call_count, 1)  # FastAPI already has the request; a retry would run it twice
            self.assertIn("not retried", logs.output[0])

    def test_connect_error_on_coordinate_all_still_retries(self) -> None:
        with (
            patch("monitoring.tasks.httpx.post", side_effect=httpx.ConnectError("refused")) as post,
            patch("core.ai_tasks.random.uniform", return_value=0),
            self.assertLogs("monitoring.tasks", level="WARNING"),
        ):
            coordinate_all.delay("cron")
        self.assertEqual(post.call_count, 4)

    def test_coordinate_all_waits_longer_than_a_single_patient(self) -> None:
        with patch("monitoring.tasks.httpx.post", return_value=_ok()) as post:
            coordinate_all.delay("cron")
        self.assertEqual(post.call_args.kwargs["timeout"], 780.0)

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
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="skipper", password="test", role="patient")
        self.factory = APIRequestFactory()

    def _patch(self, view, pk: int, new_status: str):
        request = self.factory.patch("/x", {"status": new_status}, format="json")
        force_authenticate(request, user=self.patient)
        return view.as_view()(request, pk=pk)

    def _assert_skip_enqueues(self, view, pk: int) -> None:
        with (
            patch("threading.Thread", side_effect=AssertionError("no thread")),
            patch("nutrition.views.coordinate_patient.delay") as delay,
            self.captureOnCommitCallbacks(execute=True),
        ):
            resp = self._patch(view, pk, "skipped")
        self.assertEqual(resp.status_code, 200)
        delay.assert_called_once_with(self.patient.pk, "nutrition_skip")

    def test_exercise_skip_enqueues_coordination(self) -> None:
        session = ExerciseSession.objects.create(
            patient=self.patient, title="Walk", intensity="low", duration_minutes=20,
            scheduled_for=timezone.now() + timedelta(days=1),
        )
        self._assert_skip_enqueues(ExerciseStatusView, session.pk)

    def test_meal_skip_enqueues_coordination(self) -> None:
        plan = WeeklyWellnessPlan.objects.create(patient=self.patient, week_start=timezone.now().date())
        meal = Meal.objects.create(
            wellness_plan=plan, day_index=0, meal_type="lunch", name="Salad", description="d",
            calories_kcal=1, carbs_g=1, protein_g=1, fat_g=1, sugar_g=1,
            glycemic_index="low", glycemic_load="low", diabetes_rationale="r",
        )
        self._assert_skip_enqueues(MealStatusView, meal.pk)

    def test_skip_survives_broker_outage(self) -> None:
        session = ExerciseSession.objects.create(
            patient=self.patient, title="Walk", intensity="low", duration_minutes=20,
            scheduled_for=timezone.now() + timedelta(days=1),
        )
        with (
            patch("nutrition.views.coordinate_patient.delay", side_effect=OperationalError("redis down")),
            self.assertLogs("core.ai_tasks", level="ERROR") as logs,
            self.captureOnCommitCallbacks(execute=True),
        ):
            resp = self._patch(ExerciseStatusView, session.pk, "skipped")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("could not enqueue monitoring.coordinate_patient", logs.output[0])
        session.refresh_from_db()
        self.assertEqual(session.status, "skipped")

    def test_non_skip_status_does_not_enqueue(self) -> None:
        session = ExerciseSession.objects.create(
            patient=self.patient, title="Walk", intensity="low", duration_minutes=20,
            scheduled_for=timezone.now() + timedelta(days=1),
        )
        with (
            patch("nutrition.views.coordinate_patient.delay") as delay,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self._patch(ExerciseStatusView, session.pk, "completed")
        delay.assert_not_called()


class CoordinationCommandTests(TestCase):
    def test_command_uses_shared_function(self) -> None:
        with patch(
            "monitoring.management.commands.run_coordination_agent.run_coordinate_all",
            return_value={"patients_processed": 1},
        ) as shared:
            call_command("run_coordination_agent", trigger="manual", stdout=StringIO())
        shared.assert_called_once_with("manual")

    def test_beat_schedule_has_nightly_entry(self) -> None:
        from django.conf import settings

        entry = settings.CELERY_BEAT_SCHEDULE["coordinate-all-nightly"]
        self.assertEqual(entry["task"], "monitoring.coordinate_all")
        self.assertEqual(entry["kwargs"], {"trigger": "cron"})
        self.assertEqual(entry["schedule"], crontab(hour=2, minute=0))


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
