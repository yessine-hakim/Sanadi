from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from users.models import PatientProfile

User = get_user_model()
_PASSWORD = "correct-horse-battery-9"


class RegisterTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def _register(self, **overrides):
        payload = {"username": "newpat", "email": "p@example.com", "password": _PASSWORD, "role": "patient"}
        payload.update(overrides)
        with patch("monitoring.risk_refresh.httpx.post") as post, self.captureOnCommitCallbacks(execute=True):
            post.return_value.status_code = 200
            response = self.client.post("/api/auth/register/", payload, content_type="application/json")
        return response, post

    def test_status_error_does_not_fail_a_saved_signup(self) -> None:
        with patch("core.auth_views.refresh_glycemic_status", side_effect=RuntimeError("boom")):
            response, _ = self._register(hba1c_level="6.5")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(PatientProfile.objects.filter(user__username="newpat").exists())

    def test_valid_patient_creates_user_and_profile(self) -> None:
        response, _ = self._register(hba1c_level="6.5", blood_glucose_level=110)
        self.assertEqual(response.status_code, 201)
        profile = PatientProfile.objects.get(user__username="newpat")
        self.assertEqual(float(profile.hba1c_level), 6.5)

    def test_bad_profile_value_is_400_and_creates_nothing(self) -> None:
        response, _ = self._register(hba1c_level="not-a-number")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username="newpat").exists())

    def test_empty_optional_fields_are_ignored(self) -> None:
        response, _ = self._register(hba1c_level="", date_of_birth="", diabetes_type="")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(PatientProfile.objects.get(user__username="newpat").diabetes_type, "Type 2")

    def test_common_password_is_rejected(self) -> None:
        response, _ = self._register(password="12345678")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username="newpat").exists())

    def test_risk_refresh_uses_ai_service_url(self) -> None:
        _, post = self._register()
        self.assertTrue(post.call_args.args[0].startswith(f"{settings.AI_SERVICE_URL}/monitoring/internal/refresh-tier/"))

    def test_register_requires_email(self) -> None:
        response, _ = self._register(email="")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json())

    def test_register_refuses_email_in_use(self) -> None:
        User.objects.create_user("other", "P@Example.com", "x-pass-12345")
        response, _ = self._register()
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json())

    def test_register_queues_verify(self) -> None:
        with patch("core.auth_views.enqueue_after_commit") as enqueue:
            response, _ = self._register()
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="newpat")
        self.assertEqual(enqueue.call_args.args[1:], (user.pk, "verify"))

    def test_login_is_rate_limited(self) -> None:
        codes = [
            self.client.post(
                "/api/auth/token/", {"username": "nobody", "password": "wrong"}, content_type="application/json"
            ).status_code
            for _ in range(11)
        ]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)
