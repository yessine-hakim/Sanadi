from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from users.models import DoctorProfile, PatientCaregiverLink, PatientDoctorLink

User = get_user_model()
BASE = "/api/v1/care-circle"


class CareCircleTestCase(TestCase):
    """A verified doctor, a patient linked to them, an accepted caregiver, and an outsider of each role."""

    def setUp(self):
        self.doctor = User.objects.create_user(username="cc-doc", password="x", role="doctor", first_name="Dana", last_name="Doc")
        DoctorProfile.objects.create(user=self.doctor, is_verified=True, specialization="Endocrinology")
        self.patient = User.objects.create_user(username="cc-pat", password="x", role="patient")
        self.caregiver = User.objects.create_user(username="cc-care", password="x", role="caregiver")
        self.other_patient = User.objects.create_user(username="cc-pat2", password="x", role="patient")
        self.other_caregiver = User.objects.create_user(username="cc-care2", password="x", role="caregiver")
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        PatientCaregiverLink.objects.create(patient=self.patient, caregiver=self.caregiver, status="accepted")

    def as_user(self, user) -> APIClient:
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        return client

    def get(self, user, path, params=None):
        return self.as_user(user).get(f"{BASE}/{path}", params or {})

    def post(self, user, path, body=None):
        return self.as_user(user).post(f"{BASE}/{path}", body or {}, format="json")

    def delete(self, user, path):
        return self.as_user(user).delete(f"{BASE}/{path}")
