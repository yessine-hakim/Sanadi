from __future__ import annotations

import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from consent.testing import grant_all
from documents.models import MedicalDocument
from documents.serializers import MedicalDocumentSerializer
from documents.tasks import process_upload
from documents.views import DocumentDetailView, DocumentListCreateView
from users.models import DoctorProfile, PatientCaregiverLink, PatientDoctorLink

User = get_user_model()

OCR = "GLYCEMIE 5.83 mmol/L (patient name and lab details)"


class RawOcrVisibilityTests(TestCase):
    """Caregivers never receive the OCR'd text of a document; the rest of the access rule is unchanged."""

    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="ocr-pat", password="x", role="patient")
        self.doctor = User.objects.create_user(username="ocr-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        grant_all(self.patient)
        self.caregiver = User.objects.create_user(username="ocr-care", password="x", role="caregiver")
        PatientCaregiverLink.objects.create(patient=self.patient, caregiver=self.caregiver, status="accepted")
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="lab.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/lab.pdf",
            processing_status=MedicalDocument.ProcessingStatus.COMPLETED,
            raw_ocr_text=OCR,
        )

    def _detail(self, user):
        request = APIRequestFactory().get(f"/documents/{self.doc.pk}")
        force_authenticate(request, user=user)
        return DocumentDetailView.as_view()(request, pk=self.doc.pk)

    def test_detail_shows_the_text_to_the_patient_and_a_linked_doctor(self) -> None:
        for user in (self.patient, self.doctor):
            with self.subTest(role=user.role):
                response = self._detail(user)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["raw_ocr_text"], OCR)

    def test_detail_hides_the_text_from_a_linked_caregiver(self) -> None:
        response = self._detail(self.caregiver)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["raw_ocr_text"])

    def test_serializer_fails_closed_without_a_request(self) -> None:
        self.assertIsNone(MedicalDocumentSerializer(self.doc).data["raw_ocr_text"])

    def test_serializer_with_a_request_shows_the_text_except_to_caregivers(self) -> None:
        for user, expected in ((self.patient, OCR), (self.doctor, OCR), (self.caregiver, None)):
            with self.subTest(role=user.role):
                request = SimpleNamespace(user=user)
                data = MedicalDocumentSerializer(self.doc, context={"request": request}).data
                self.assertEqual(data["raw_ocr_text"], expected)

    def test_upload_response_is_built_with_the_request_context(self) -> None:
        request = APIRequestFactory().post(
            "/documents",
            {"patient_id": self.patient.pk, "file": SimpleUploadedFile("a.pdf", b"%PDF-1", content_type="application/pdf")},
            format="multipart",
        )
        force_authenticate(request, user=self.patient)
        with (
            tempfile.TemporaryDirectory() as docs,
            override_settings(DOCUMENTS_ROOT=docs),
            patch.object(process_upload, "delay"),
            patch("documents.views.MedicalDocumentSerializer", wraps=MedicalDocumentSerializer) as spy,
        ):
            response = DocumentListCreateView.as_view()(request)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(spy.call_args.kwargs["context"]["request"].user, self.patient)
