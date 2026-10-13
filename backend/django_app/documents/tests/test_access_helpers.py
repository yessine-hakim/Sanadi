from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from documents.access import parse_int, resolve_patient_scope
from monitoring.views import MonitoringTimelineView
from users.models import DoctorProfile, PatientCaregiverLink, PatientDoctorLink

User = get_user_model()


class ParseIntTests(TestCase):
    def test_falls_back_on_garbage(self) -> None:
        for raw in (None, "", "abc", "1.5", [], {}):
            self.assertEqual(parse_int(raw, 50), 50, raw)

    def test_parses_numbers(self) -> None:
        self.assertEqual(parse_int("7", 50), 7)
        self.assertEqual(parse_int(7, 50), 7)


class ResolvePatientScopeTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="pat", password="x", role="patient")
        self.doctor = User.objects.create_user(username="doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        self.caregiver = User.objects.create_user(username="care", password="x", role="caregiver")

    def test_patient_scope_is_self(self) -> None:
        self.assertEqual(resolve_patient_scope(self.patient, None), ([self.patient.pk], None))

    def test_doctor_scope_is_linked_patients(self) -> None:
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self.assertEqual(resolve_patient_scope(self.doctor, None), ([self.patient.pk], None))

    def test_caregiver_scope_is_accepted_links_only(self) -> None:
        PatientCaregiverLink.objects.create(patient=self.patient, caregiver=self.caregiver, status="pending")
        self.assertEqual(resolve_patient_scope(self.caregiver, None), ([], None))

    def test_explicit_id_without_access_is_403(self) -> None:
        ids, error = resolve_patient_scope(self.caregiver, str(self.patient.pk))
        self.assertIsNone(ids)
        self.assertEqual(error.status_code, 403)

    def test_explicit_garbage_id_is_400(self) -> None:
        ids, error = resolve_patient_scope(self.patient, "abc")
        self.assertEqual(error.status_code, 400)

    def test_timeline_survives_a_garbage_limit(self) -> None:
        request = APIRequestFactory().get("/monitoring/timeline?limit=abc")
        force_authenticate(request, user=self.patient)
        self.assertEqual(MonitoringTimelineView.as_view()(request).status_code, 200)
