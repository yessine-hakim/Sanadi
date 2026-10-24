from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from documents.models import MedicalDocument
from documents.services.pipeline import extract_document
from monitoring.models import GlycemicStatus, PatientLabResult

User = get_user_model()


class PipelineLabResultPersistenceTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="patient-labs", password="test", role="patient")
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="lab-report.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/lab-report.pdf",
            processing_status=MedicalDocument.ProcessingStatus.PENDING,
        )

    @patch("documents.services.pipeline.read_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_pipeline_persists_lab_results_for_monitoring(
        self,
        mock_client_class: Mock,
        mock_read_medical_file: Mock,
    ) -> None:
        mock_read_medical_file.return_value = b"%PDF"

        mock_response = Mock()
        mock_response.json.return_value = {
            "raw_ocr_text": "GLYCEMIE 5.83 mmol/L\nHEMOGLOBINE GLYQUEE 5.52 %",
            "extracted_json": {
                "document_type": "lab_report",
                "date": "2026-03-31",
                "labs": [
                    {"name": "Glucose", "value": "5.83", "unit": "mmol/L"},
                    {"name": "HbA1c", "value": "5.52", "unit": "%"},
                    {"name": "HbA1c", "value": "5.52", "unit": "%"},
                ],
            },
            "extracted_json_rules": {"document_type": "lab_report"},
            "field_evidence": {},
            "status": "ok",
        }
        mock_response.raise_for_status.return_value = None

        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=None)
        mock_client.post.return_value = mock_response
        mock_client_class.return_value = mock_client

        extract_document(self.doc)

        self.doc.refresh_from_db()
        self.assertEqual(self.doc.processing_status, MedicalDocument.ProcessingStatus.COMPLETED)
        self.assertEqual(PatientLabResult.objects.filter(source_document=self.doc).count(), 2)

        glucose = PatientLabResult.objects.get(source_document=self.doc, normalized_name="glucose")
        self.assertEqual(glucose.value, "5.83")
        self.assertEqual(glucose.unit, "mmol/L")
        self.assertEqual(glucose.numeric_value, 5.83)
        self.assertIsNotNone(glucose.observed_at)

    @patch("documents.services.pipeline.read_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_reprocessing_updates_matching_lab_result_in_place(
        self,
        mock_client_class: Mock,
        mock_read_medical_file: Mock,
    ) -> None:
        mock_read_medical_file.return_value = b"%PDF"

        first_response = Mock()
        first_response.json.return_value = {
            "raw_ocr_text": "CREATININE 71.6 µmol/L",
            "extracted_json": {
                "document_type": "lab_report",
                "date": "2026-03-31",
                "labs": [{"name": "Creatinine", "value": "71.6", "unit": "µmol/L"}],
            },
            "extracted_json_rules": {"document_type": "lab_report"},
            "field_evidence": {},
            "status": "ok",
        }
        first_response.raise_for_status.return_value = None

        second_response = Mock()
        second_response.json.return_value = {
            "raw_ocr_text": "CREATININE 80.2 µmol/L",
            "extracted_json": {
                "document_type": "lab_report",
                "date": "2026-03-31",
                "labs": [{"name": "Creatinine", "value": "80.2", "unit": "µmol/L"}],
            },
            "extracted_json_rules": {"document_type": "lab_report"},
            "field_evidence": {},
            "status": "ok",
        }
        second_response.raise_for_status.return_value = None

        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=None)
        mock_client.post.side_effect = [first_response, second_response]
        mock_client_class.return_value = mock_client

        extract_document(self.doc)
        extract_document(self.doc)

        rows = list(PatientLabResult.objects.filter(source_document=self.doc))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].value, "80.2")
        self.assertEqual(rows[0].unit, "µmol/L")

    @patch("documents.services.pipeline.read_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_undated_lab_reprocessed_late_in_utc_day_updates_in_place(
        self,
        mock_client_class: Mock,
        mock_read_medical_file: Mock,
    ) -> None:
        # 23:30 UTC is 00:30 the next day in Africa/Tunis: the UTC and local dates differ.
        MedicalDocument.objects.filter(pk=self.doc.pk).update(
            created_at=datetime(2026, 3, 31, 23, 30, tzinfo=timezone.utc)
        )
        self.doc.refresh_from_db()

        def response_for(value: str) -> Mock:
            response = Mock()
            response.json.return_value = {
                "raw_ocr_text": f"CREATININE {value} mg/L",
                "extracted_json": {
                    "document_type": "lab_report",
                    "labs": [{"name": "Creatinine", "value": value, "unit": "mg/L"}],
                },
                "extracted_json_rules": {"document_type": "lab_report"},
                "field_evidence": {},
                "status": "ok",
            }
            response.raise_for_status.return_value = None
            return response

        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=None)
        mock_client.post.side_effect = [response_for("8.1"), response_for("9.4")]
        mock_client_class.return_value = mock_client

        extract_document(self.doc)
        extract_document(self.doc)

        rows = list(PatientLabResult.objects.filter(source_document=self.doc))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].value, "9.4")

    @patch("documents.services.pipeline.read_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_impossible_extracted_date_is_treated_as_no_date(
        self,
        mock_client_class: Mock,
        mock_read_medical_file: Mock,
    ) -> None:
        response = Mock()
        response.json.return_value = {
            "raw_ocr_text": "GLYCEMIE 5.83 mmol/L",
            "extracted_json": {
                "document_type": "lab_report",
                "date": "2026-02-30",
                "labs": [{"name": "Glucose", "value": "5.83", "unit": "mmol/L"}],
            },
            "extracted_json_rules": {"document_type": "lab_report"},
            "field_evidence": {},
            "status": "ok",
        }
        response.raise_for_status.return_value = None
        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=None)
        mock_client.post.return_value = response
        mock_client_class.return_value = mock_client

        extract_document(self.doc)

        self.doc.refresh_from_db()
        self.assertEqual(self.doc.processing_status, MedicalDocument.ProcessingStatus.COMPLETED)
        lab = PatientLabResult.objects.get(source_document=self.doc)
        self.assertEqual(lab.observed_at, self.doc.created_at)

    def _hba1c_client(self, mock_client_class: Mock) -> None:
        response = Mock()
        response.json.return_value = {
            "raw_ocr_text": "HbA1c 7.3 %",
            "extracted_json": {
                "document_type": "lab_report",
                "date": "2026-03-31",
                "labs": [{"name": "HbA1c", "value": "7.3", "unit": "%"}],
            },
            "extracted_json_rules": {"document_type": "lab_report"},
            "field_evidence": {},
            "status": "ok",
        }
        response.raise_for_status.return_value = None
        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=None)
        mock_client.post.return_value = response
        mock_client_class.return_value = mock_client

    @patch("monitoring.glycemic_service.trigger_fusion_refresh")
    @patch("documents.services.pipeline.read_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_lab_pipeline_triggers_refresh_only_after_commit(
        self, mock_client_class: Mock, mock_read_medical_file: Mock, trigger: Mock
    ) -> None:
        self._hba1c_client(mock_client_class)

        with self.captureOnCommitCallbacks(execute=True):
            extract_document(self.doc)
            trigger.assert_not_called()  # the transaction is still open
            self.assertTrue(GlycemicStatus.objects.filter(patient=self.patient).exists())  # upserted, uncommitted

        trigger.assert_called_once_with(self.patient.pk)

    @patch("documents.services.pipeline.refresh_glycemic_status", side_effect=RuntimeError("boom"))
    @patch("documents.services.pipeline.read_medical_file")
    @patch("documents.services.pipeline.httpx.Client")
    def test_status_refresh_failure_does_not_break_the_lab_pipeline(
        self, mock_client_class: Mock, mock_read_medical_file: Mock, _refresh: Mock
    ) -> None:
        self._hba1c_client(mock_client_class)

        extract_document(self.doc)

        self.doc.refresh_from_db()
        self.assertEqual(self.doc.processing_status, MedicalDocument.ProcessingStatus.COMPLETED)
        self.assertEqual(PatientLabResult.objects.filter(source_document=self.doc).count(), 1)
