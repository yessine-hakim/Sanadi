from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from carecircle.views import AvailableDoctorsView, MyDoctorView
from users.access import can_access_patient_documents
from users.doctor_scope import patient_ids_for_doctor
from users.models import DoctorProfile, PatientDoctorLink

User = get_user_model()


class DoctorVerificationTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.patient = User.objects.create_user(username="pat", password="x", role="patient")
        self.doctor = User.objects.create_user(username="doc", password="x", role="doctor")
        self.profile = DoctorProfile.objects.create(user=self.doctor)
        self.factory = APIRequestFactory()

    def _verify(self, value: bool = True) -> None:
        self.profile.is_verified = value
        self.profile.save(update_fields=["is_verified"])

    def test_new_doctor_is_unverified(self) -> None:
        self.assertFalse(self.profile.is_verified)

    def test_unverified_doctor_has_no_access_even_with_a_link(self) -> None:
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self.assertFalse(can_access_patient_documents(self.doctor, self.patient.pk))
        self.assertEqual(patient_ids_for_doctor(self.doctor), [])

    def test_verified_linked_doctor_has_access(self) -> None:
        self._verify()
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self.assertTrue(can_access_patient_documents(self.doctor, self.patient.pk))
        self.assertEqual(patient_ids_for_doctor(self.doctor), [self.patient.pk])

    def test_revoking_verification_removes_access_immediately(self) -> None:
        self._verify()
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self._verify(False)
        self.assertFalse(can_access_patient_documents(self.doctor, self.patient.pk))
        self.assertEqual(patient_ids_for_doctor(self.doctor), [])

    def test_doctor_with_no_profile_row_has_no_access(self) -> None:
        bare = User.objects.create_user(username="bare", password="x", role="doctor")
        PatientDoctorLink.objects.create(patient=self.patient, doctor=bare)
        self.assertFalse(can_access_patient_documents(bare, self.patient.pk))

    def test_available_doctors_lists_only_verified(self) -> None:
        request = self.factory.get("/care-circle/available-doctors")
        force_authenticate(request, user=self.patient)
        self.assertEqual(AvailableDoctorsView.as_view()(request).data["total"], 0)
        self._verify()
        request = self.factory.get("/care-circle/available-doctors")
        force_authenticate(request, user=self.patient)
        self.assertEqual(AvailableDoctorsView.as_view()(request).data["total"], 1)

    def test_patient_cannot_link_unverified_doctor(self) -> None:
        request = self.factory.post("/care-circle/my-doctor", {"doctor_id": self.doctor.pk}, format="json")
        force_authenticate(request, user=self.patient)
        self.assertEqual(MyDoctorView.as_view()(request).status_code, 404)
        self.assertFalse(PatientDoctorLink.objects.exists())

    def test_signup_cannot_self_verify(self) -> None:
        payload = {
            "username": "sneaky", "email": "s@example.com", "password": "correct-horse-battery-9",
            "role": "doctor", "license_number": "X1", "is_verified": True,
        }
        with patch("monitoring.risk_refresh.httpx.post"):
            response = self.client.post("/api/auth/register/", payload, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertFalse(DoctorProfile.objects.get(user__username="sneaky").is_verified)
