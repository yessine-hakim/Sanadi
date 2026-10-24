from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from monitoring.glycemic_service import current_status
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

    def test_invalid_context_saves_nothing_not_even_user_fields(self) -> None:
        self.patient.first_name = "Before"
        self.patient.save()
        response = self._patch(first_name="After", blood_glucose_context="after_pizza")
        self.assertEqual(response.status_code, 400)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.first_name, "Before")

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

    def _register(self, **fields):
        payload = {"username": "newpat", "email": "p@example.com", "password": _PASSWORD, "role": "patient", **fields}
        with patch("monitoring.risk_refresh.httpx.post") as post:
            post.return_value.status_code = 200
            return APIClient().post("/api/auth/register/", payload, format="json")

    def test_register_without_glycemic_fields_leaves_timestamp_null(self) -> None:
        self.assertEqual(self._register(allergies="none").status_code, 201)
        self.assertIsNone(PatientProfile.objects.get(user__username="newpat").glycemic_values_updated_at)

    def test_register_rejects_invalid_context(self) -> None:
        self.assertEqual(self._register(blood_glucose_context="after_pizza").status_code, 400)
        self.assertFalse(User.objects.filter(username="newpat").exists())

    def test_resaving_the_same_form_does_not_move_timestamp_or_refresh(self) -> None:
        form = {  # the profile page sends the whole form, numbers as strings
            "first_name": "Ana", "height_cm": "170.0", "weight_kg": "70.0", "allergies": "",
            "hba1c_level": "6.10", "blood_glucose_level": "130", "blood_glucose_context": "fasting",
            "diabetes_diagnosed": False,
        }
        with patch("documents.views.refresh_glycemic_status") as refresh:
            self.assertEqual(self._patch(**form).status_code, 200)
            refresh.assert_called_once_with(self.patient.pk)
            self.profile.refresh_from_db()
            stamp = self.profile.glycemic_values_updated_at
            self.assertIsNotNone(stamp)
            refresh.reset_mock()

            self.assertEqual(self._patch(**{**form, "hba1c_level": 6.1, "blood_glucose_level": 130}).status_code, 200)
            refresh.assert_not_called()
            self.profile.refresh_from_db()
            self.assertEqual(self.profile.glycemic_values_updated_at, stamp)

            self.assertEqual(self._patch(**{**form, "hba1c_level": "6.4"}).status_code, 200)
            refresh.assert_called_once_with(self.patient.pk)
            self.profile.refresh_from_db()
            self.assertGreater(self.profile.glycemic_values_updated_at, stamp)

    def test_diagnosed_change_refreshes_without_moving_timestamp(self) -> None:
        self._patch(hba1c_level=6.1)
        self.profile.refresh_from_db()
        stamp = self.profile.glycemic_values_updated_at
        with patch("documents.views.refresh_glycemic_status") as refresh:
            self.assertEqual(self._patch(hba1c_level=6.1, diabetes_diagnosed=True).status_code, 200)
        refresh.assert_called_once_with(self.patient.pk)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.glycemic_values_updated_at, stamp)

    def test_unrelated_patch_leaves_timestamp_unchanged(self) -> None:
        self._patch(hba1c_level=6.1)
        self.profile.refresh_from_db()
        stamp = self.profile.glycemic_values_updated_at
        self.assertIsNotNone(stamp)
        self.assertEqual(self._patch(weight_kg=80, diabetes_diagnosed=True).status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.glycemic_values_updated_at, stamp)

    def _make_legacy(self) -> None:
        # saved before values were dated: hba1c set, timestamp None
        PatientProfile.objects.filter(pk=self.profile.pk).update(hba1c_level=5.5)

    def test_identical_resave_dates_a_legacy_profile_once_and_clears_the_flag(self) -> None:
        self._make_legacy()
        self.assertTrue(current_status(self.patient.pk)["undated_profile_values"])
        with patch("documents.views.refresh_glycemic_status") as refresh:
            self.assertEqual(self._patch(hba1c_level="5.50").status_code, 200)
        refresh.assert_called_once_with(self.patient.pk)
        self.profile.refresh_from_db()
        self.assertIsNotNone(self.profile.glycemic_values_updated_at)
        self.assertFalse(current_status(self.patient.pk)["undated_profile_values"])

    def test_dated_profile_resaved_unchanged_is_untouched(self) -> None:
        self._patch(hba1c_level=6.1)
        self.profile.refresh_from_db()
        stamp = self.profile.glycemic_values_updated_at
        with patch("documents.views.refresh_glycemic_status") as refresh:
            self._patch(hba1c_level="6.10")
        refresh.assert_not_called()
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.glycemic_values_updated_at, stamp)

    def test_legacy_profile_saved_with_only_unrelated_fields_stays_undated(self) -> None:
        self._make_legacy()
        with patch("documents.views.refresh_glycemic_status") as refresh:
            self.assertEqual(self._patch(weight_kg=80).status_code, 200)
        refresh.assert_not_called()
        self.profile.refresh_from_db()
        self.assertIsNone(self.profile.glycemic_values_updated_at)
