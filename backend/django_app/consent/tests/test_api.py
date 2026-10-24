from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from consent import policy
from consent.models import ConsentRecord
from coordination.tests.factories import _make_user, make_doctor, make_patient


def _client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class ConsentApiTests(TestCase):
    def test_get_lists_role_kinds_and_history(self):
        patient, doctor = make_patient(), make_doctor()
        self.assertEqual(set(_client(patient).get("/api/v1/consent").data["kinds"]), {"ai_processing", "camera", "voice"})
        self.assertEqual(set(_client(doctor).get("/api/v1/consent").data["kinds"]), {"professional_terms"})
        for i in range(25):
            ConsentRecord.objects.create(user=patient, kind="camera", granted=bool(i % 2), version="v")
        self.assertEqual(len(_client(patient).get("/api/v1/consent").data["history"]), 20)

    def test_post_grants_and_returns_state(self):
        patient = make_patient()
        r = _client(patient).post("/api/v1/consent", {"grants": {"ai_processing": True, "camera": True}}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data["required_ok"])
        self.assertTrue(r.data["kinds"]["camera"]["granted"])
        self.assertIsNone(r.data["kinds"]["voice"])

    def test_post_camera_with_ai_false_is_400(self):
        r = _client(make_patient()).post(
            "/api/v1/consent", {"grants": {"ai_processing": False, "camera": True}}, format="json"
        )
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["detail"], "invalid_consent")
        self.assertEqual(r.data["kinds"], ["camera"])

    def test_first_ai_grant_triggers_tier_refresh(self):
        patient = make_patient()
        c = _client(patient)
        with patch("consent.views._trigger_fusion_refresh") as refresh:
            with self.captureOnCommitCallbacks(execute=True):
                c.post("/api/v1/consent", {"grants": {"ai_processing": True}}, format="json")
            refresh.assert_called_once_with(patient.pk)
            refresh.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                c.post("/api/v1/consent", {"grants": {"ai_processing": True}}, format="json")
                c.post("/api/v1/consent", {"grants": {"camera": True}}, format="json")
            refresh.assert_not_called()

    def test_post_wrong_kind_for_role_is_400(self):
        r = _client(make_doctor()).post("/api/v1/consent", {"grants": {"camera": True}}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_me_has_consent_summary(self):
        r = _client(make_patient()).get("/api/v1/users/me")
        self.assertEqual(
            r.data["consent"], {"required_ok": False, "camera": False, "voice": False, "version": "2026-10-v1"}
        )
        admin = _make_user("", is_superuser=True)
        self.assertTrue(_client(admin).get("/api/v1/users/me").data["consent"]["required_ok"])

    def test_synthetic_command_grants_consent(self):
        call_command("generate_synthetic_datasets", verbosity=0)
        users = get_user_model().objects.filter(username__endswith=".synthetic") | get_user_model().objects.filter(
            username__contains=".synthetic."
        )
        self.assertTrue(users.exists())
        for u in users:
            self.assertTrue(policy.required_ok(u), u.username)
            if u.role == "patient":
                self.assertTrue(policy.has(u.pk, "camera") and policy.has(u.pk, "voice"))
