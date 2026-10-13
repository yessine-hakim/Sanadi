from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from kids.models import KidsProfile
from kids.views import KidsProfileView
from users.models import PatientCaregiverLink

User = get_user_model()


class KidsAccessTests(TestCase):
    def setUp(self) -> None:
        self.child = User.objects.create_user(username="child", password="x", role="patient")
        self.other_child = User.objects.create_user(username="other", password="x", role="patient")
        self.caregiver = User.objects.create_user(username="parent", password="x", role="caregiver")
        self.doctor = User.objects.create_user(username="doc", password="x", role="doctor")
        self.factory = APIRequestFactory()

    def _get(self, user, query: str = ""):
        request = self.factory.get(f"/kids/profile{query}")
        force_authenticate(request, user=user)
        return KidsProfileView.as_view()(request)

    def test_unlinked_doctor_is_denied(self) -> None:
        self.assertEqual(self._get(self.doctor, f"?patient_id={self.child.pk}").status_code, 403)
        self.assertFalse(KidsProfile.objects.filter(patient=self.child).exists())

    def test_unlinked_caregiver_is_denied(self) -> None:
        self.assertEqual(self._get(self.caregiver, f"?patient_id={self.child.pk}").status_code, 403)

    def test_caregiver_with_pending_invitation_is_denied(self) -> None:
        PatientCaregiverLink.objects.create(patient=self.child, caregiver=self.caregiver, status="pending")
        self.assertEqual(self._get(self.caregiver, f"?patient_id={self.child.pk}").status_code, 403)

    def test_caregiver_with_accepted_link_is_allowed(self) -> None:
        PatientCaregiverLink.objects.create(patient=self.child, caregiver=self.caregiver, status="accepted")
        self.assertEqual(self._get(self.caregiver, f"?patient_id={self.child.pk}").status_code, 200)

    def test_non_patient_without_patient_id_gets_400(self) -> None:
        self.assertEqual(self._get(self.caregiver).status_code, 400)

    def test_non_numeric_patient_id_gets_400(self) -> None:
        self.assertEqual(self._get(self.caregiver, "?patient_id=abc").status_code, 400)

    def test_patient_always_acts_on_self(self) -> None:
        self.assertEqual(self._get(self.child, f"?patient_id={self.other_child.pk}").status_code, 200)
        self.assertTrue(KidsProfile.objects.filter(patient=self.child).exists())
        self.assertFalse(KidsProfile.objects.filter(patient=self.other_child).exists())
