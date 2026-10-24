from __future__ import annotations

from datetime import date
from unittest.mock import patch

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from consent.testing import grant_all
from nutrition.models import WeeklyWellnessPlan
from nutrition.tasks import generate_plan, regenerate_day
from nutrition.views import WellnessPlanGenerateView, WellnessPlanRegenerateDayView

User = get_user_model()


def _fastapi(code: int, **kw) -> httpx.Response:
    return httpx.Response(code, request=httpx.Request("POST", "http://ai.test/wellness/weekly-plan/generate"), **kw)


class WellnessPlanAiErrorTests(TestCase):
    """FastAPI's 429 (daily AI cap) and 503 (AI unavailable) reach the client via generation_error (spec 2.6)."""

    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="wellness-patient", password="test", role="patient")
        grant_all(self.patient)
        self.factory = APIRequestFactory()

    def _generate(self, fastapi_response: httpx.Response) -> WeeklyWellnessPlan:
        request = self.factory.post("/wellness-plan/generate", {}, format="json")
        force_authenticate(request, user=self.patient)
        with patch.object(generate_plan, "delay"):
            resp = WellnessPlanGenerateView.as_view()(request)
        self.assertEqual(resp.status_code, 202)
        with patch("nutrition.tasks.httpx.post", return_value=fastapi_response):
            generate_plan.delay(resp.data["id"])
        return WeeklyWellnessPlan.objects.get(pk=resp.data["id"])

    def test_generate_passes_through_quota_429_with_fastapi_detail(self) -> None:
        plan = self._generate(_fastapi(429, json={"detail": "Daily AI usage limit reached. Try again tomorrow."}))
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.FAILED)
        self.assertEqual(plan.generation_error, "Daily AI usage limit reached. Try again tomorrow.")

    def test_generate_passes_through_503_with_fixed_message_when_body_is_not_json(self) -> None:
        with patch("core.ai_tasks.random.uniform", return_value=0):  # 503 is transient: retried, then failed
            plan = self._generate(_fastapi(503, text="<html>bad gateway</html>"))
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.FAILED)
        self.assertEqual(plan.generation_error, "AI service temporarily unavailable.")

    def test_generate_other_errors_fail_with_status_in_reason(self) -> None:
        plan = self._generate(_fastapi(500, text="boom"))
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.FAILED)
        self.assertEqual(plan.generation_error, "AI service error: HTTP 500")

    def test_regenerate_day_passes_through_quota_429(self) -> None:
        plan = WeeklyWellnessPlan.objects.create(
            patient=self.patient, week_start=date(2026, 10, 12), status=WeeklyWellnessPlan.Status.READY
        )
        request = self.factory.post(f"/wellness-plan/{plan.pk}/regenerate-day", {"day_index": 2}, format="json")
        force_authenticate(request, user=self.patient)
        with patch.object(regenerate_day, "delay"):
            resp = WellnessPlanRegenerateDayView.as_view()(request, pk=plan.pk)
        self.assertEqual(resp.status_code, 202)
        quota = _fastapi(429, json={"detail": "Daily AI usage limit reached. Try again tomorrow."})
        with patch("nutrition.tasks.httpx.post", return_value=quota):
            regenerate_day.delay(plan.pk, 2)
        plan.refresh_from_db()
        self.assertIsNone(plan.regenerating_day)
        self.assertEqual(plan.generation_error, "Daily AI usage limit reached. Try again tomorrow.")
