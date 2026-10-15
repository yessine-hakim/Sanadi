from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from core.schema_testing import assert_conforms
from documents.api_schemas import DocumentListResponseSerializer, MeSerializer
from documents.models import MedicalDocument
from documents.serializers import MedicalDocumentListSerializer, MedicalDocumentSerializer
from documents.views import DocumentDetailView, DocumentListCreateView, MeView
from users.models import DoctorProfile, PatientProfile

User = get_user_model()


class DocumentSchemaConformanceTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="schema-pat", password="x", role="patient")
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="scan.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/scan.pdf",
            processing_status=MedicalDocument.ProcessingStatus.COMPLETED,
            extracted_json={"document_type": "unknown"},
        )
        self.factory = APIRequestFactory()

    def _get(self, view, path, user, **kwargs):
        request = self.factory.get(path)
        force_authenticate(request, user=user)
        return view.as_view()(request, **kwargs)

    def test_me_conforms(self):
        response = self._get(MeView, "/users/me", self.patient)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, MeSerializer, response.data)

    def test_me_conforms_patient_with_full_profile(self):
        PatientProfile.objects.update_or_create(
            user=self.patient,
            defaults=dict(
                date_of_birth=date(1980, 5, 17),
                gender="Male",
                weight_kg=Decimal("82.5"),
                height_cm=Decimal("178.0"),
                hypertension=True,
                heart_disease=False,
                smoking_status="never",
                hba1c_level=Decimal("7.20"),
                blood_glucose_level=140,
                diabetes_type="Type 2",
                allergies=["peanuts"],
            ),
        )
        response = self._get(MeView, "/users/me", self.patient)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, MeSerializer, response.data)
        self.assertEqual(set(response.data), set(MeSerializer().fields) - {"is_verified"})

    def test_me_conforms_patient_with_null_profile_fields(self):
        PatientProfile.objects.update_or_create(
            user=self.patient,
            defaults=dict(
                date_of_birth=None, gender=None, weight_kg=None, height_cm=None, hypertension=None,
                heart_disease=None, smoking_status=None, hba1c_level=None, blood_glucose_level=None,
            ),
        )
        response = self._get(MeView, "/users/me", self.patient)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, MeSerializer, response.data)
        self.assertIn("age", response.data)

    def test_me_conforms_doctor(self):
        for verified in (True, False):
            with self.subTest(verified=verified):
                doctor = User.objects.create_user(username=f"schema-doc-{verified}", password="x", role="doctor")
                DoctorProfile.objects.update_or_create(user=doctor, defaults={"is_verified": verified})
                response = self._get(MeView, "/users/me", doctor)
                self.assertEqual(response.status_code, 200)
                assert_conforms(self, MeSerializer, response.data)
                self.assertIs(response.data["is_verified"], verified)

    def test_list_conforms(self):
        response = self._get(DocumentListCreateView, f"/documents?patient_id={self.patient.pk}", self.patient)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, DocumentListResponseSerializer, response.data)
        assert_conforms(self, MedicalDocumentListSerializer, response.data["items"], many=True)
        self.assertEqual(response.data["total"], 1)

    def test_detail_conforms(self):
        response = self._get(DocumentDetailView, f"/documents/{self.doc.pk}", self.patient, pk=self.doc.pk)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, MedicalDocumentSerializer, response.data)
