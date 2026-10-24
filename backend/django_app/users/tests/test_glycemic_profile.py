from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from users.models import PatientProfile

User = get_user_model()
_PASSWORD = "correct-horse-battery-9"


class GlycemicProfileTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.patient = User.objects.create_user(username="glyc-pat", password="x", role="patient")
        self.profile = PatientProfile.objects.create(user=self.patient)

    def _client(self) -> APIClient:
        # A fresh user per request, as in production: a reused instance caches its patient_profile.
        client = APIClient()
        client.force_authenticate(User.objects.get(pk=self.patient.pk))
        return client

    def _get(self):
        return self._client().get("/api/v1/users/me")

    def _patch(self, **body):
        return self._client().patch("/api/v1/users/me", body, format="json")

    def test_patch_sets_context_and_timestamp(self) -> None:
        response = self._patch(blood_glucose_level=138, blood_glucose_context="fasting")
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.blood_glucose_level, 138)
        self.assertEqual(self.profile.blood_glucose_context, "fasting")
        self.assertIsNotNone(self.profile.glycemic_values_updated_at)
        self.assertEqual(response.data["blood_glucose_context"], "fasting")
        self.assertIsNotNone(response.data["glycemic_values_updated_at"])

    def test_patch_diagnosed_flag_round_trips(self) -> None:
        self.assertFalse(self._get().data["diabetes_diagnosed"])
        self.assertEqual(self._patch(diabetes_diagnosed=True).status_code, 200)
        self.assertIs(self._get().data["diabetes_diagnosed"], True)

    def test_invalid_context_is_rejected(self) -> None:
        response = self._patch(blood_glucose_context="after_pizza")
        self.assertEqual(response.status_code, 400)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.blood_glucose_context, "unknown")

    def test_register_accepts_new_fields(self) -> None:
        payload = {
            "username": "newpat", "email": "p@example.com", "password": _PASSWORD, "role": "patient",
            "blood_glucose_level": 130, "blood_glucose_context": "random", "diabetes_diagnosed": True,
        }
        with patch("monitoring.risk_refresh.httpx.post") as post:
            post.return_value.status_code = 200
            response = APIClient().post("/api/auth/register/", payload, format="json")
        self.assertEqual(response.status_code, 201)
        profile = PatientProfile.objects.get(user__username="newpat")
        self.assertEqual(profile.blood_glucose_context, "random")
        self.assertTrue(profile.diabetes_diagnosed)
        self.assertIsNotNone(profile.glycemic_values_updated_at)

    def test_unrelated_patch_leaves_timestamp_unchanged(self) -> None:
        self._patch(hba1c_level=6.1)
        self.profile.refresh_from_db()
        stamp = self.profile.glycemic_values_updated_at
        self.assertIsNotNone(stamp)
        self.assertEqual(self._patch(weight_kg=80, diabetes_diagnosed=True).status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.glycemic_values_updated_at, stamp)
