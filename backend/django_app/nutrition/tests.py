from __future__ import annotations

from datetime import date
from unittest.mock import patch

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from nutrition.models import WeeklyWellnessPlan
from nutrition.views import WellnessPlanGenerateView, WellnessPlanRegenerateDayView

User = get_user_model()


def _fastapi(code: int, **kw) -> httpx.Response:
    return httpx.Response(code, request=httpx.Request("POST", "http://ai.test/wellness/weekly-plan/generate"), **kw)


class WellnessPlanAiErrorTests(TestCase):
    """FastAPI's 429 (daily AI cap) and 503 (AI unavailable) reach the client unchanged (spec 2.6)."""

    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="wellness-patient", password="test", role="patient")
        self.factory = APIRequestFactory()

    def _generate(self, fastapi_response: httpx.Response):
        request = self.factory.post("/wellness-plan/generate", {}, format="json")
        force_authenticate(request, user=self.patient)
        with patch("nutrition.views.httpx.post", return_value=fastapi_response):
            return WellnessPlanGenerateView.as_view()(request)

    def test_generate_passes_through_quota_429_with_fastapi_detail(self) -> None:
        resp = self._generate(_fastapi(429, json={"detail": "Daily AI usage limit reached. Try again tomorrow."}))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["detail"], "Daily AI usage limit reached. Try again tomorrow.")

    def test_generate_passes_through_503_with_fixed_message_when_body_is_not_json(self) -> None:
        resp = self._generate(_fastapi(503, text="<html>bad gateway</html>"))
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.data["detail"], "AI service temporarily unavailable.")

    def test_generate_other_errors_stay_502(self) -> None:
        resp = self._generate(_fastapi(500, text="boom"))
        self.assertEqual(resp.status_code, 502)

    def test_regenerate_day_passes_through_quota_429(self) -> None:
        plan = WeeklyWellnessPlan.objects.create(patient=self.patient, week_start=date(2026, 10, 12))
        request = self.factory.post(f"/wellness-plan/{plan.pk}/regenerate-day", {"day_index": 2}, format="json")
        force_authenticate(request, user=self.patient)
        quota = _fastapi(429, json={"detail": "Daily AI usage limit reached. Try again tomorrow."})
        with patch("nutrition.views.httpx.post", return_value=quota):
            resp = WellnessPlanRegenerateDayView.as_view()(request, pk=plan.pk)
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["detail"], "Daily AI usage limit reached. Try again tomorrow.")
