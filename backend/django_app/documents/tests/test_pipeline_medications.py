from __future__ import annotations

from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from documents.models import MedicalDocument
from documents.services.pipeline import process_document_upload
from monitoring.models import PatientMedication

User = get_user_model()

_AMOXICILLIN = {
    "name": "amoxicillin",
    "dosage": "500mg",
    "frequency": "twice daily",
    "route": "oral",
    "verification": {
        "status": "matched",
        "rxcui": "723",
        "name_display": "Amoxicillin 500 MG Oral Capsule",
    },
}


class PipelineMedicationPersistenceTests(TestCase):
    def setUp(self):
        self.patient = User.objects.create_user(username="patient1", password="test", role="patient")
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="prescription.png",
            mime_type="image/png",
            storage_path="patient_1/prescription.png",
            processing_status=MedicalDocument.ProcessingStatus.PENDING,
        )

    @patch("documents.services.pipeline.upload_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_duplicate_medication_rows_from_same_document_are_collapsed(
        self,
        mock_client_class: Mock,
        mock_upload_medical_file: Mock,
    ):
        mock_upload_medical_file.return_value = None

        response = Mock()
        response.json.return_value = {
            "raw_ocr_text": "Take amoxicillin twice daily",
            "extracted_json": {"document_type": "prescription", "medications": [_AMOXICILLIN, dict(_AMOXICILLIN)]},
            "extracted_json_rules": {"document_type": "prescription"},
            "field_evidence": {},
            "status": "ok",
        }
        response.raise_for_status.return_value = None

        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=None)
        mock_client.post.return_value = response
        mock_client_class.return_value = mock_client

        process_document_upload(self.doc, b"fake-image", "image/png")

        self.assertEqual(PatientMedication.objects.filter(source_document=self.doc).count(), 1)
