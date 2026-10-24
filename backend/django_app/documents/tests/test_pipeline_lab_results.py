from __future__ import annotations

from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from documents.models import MedicalDocument
from documents.services.pipeline import extract_document
from monitoring.glycemic_service import current_status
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

    def _upload_hba1c(self, uploaded: datetime, printed_date: str | None, value: str = "6.6") -> MedicalDocument:
        """Run the real pipeline for a new document uploaded at `uploaded`, with the HbA1c report mocked."""
        doc = MedicalDocument.objects.create(
            patient=self.patient, uploaded_by=self.patient, original_filename="l.pdf", mime_type="application/pdf",
            storage_path="l", processing_status=MedicalDocument.ProcessingStatus.PENDING,
        )
        MedicalDocument.objects.filter(pk=doc.pk).update(created_at=uploaded)
        doc.refresh_from_db()
        extracted = {"document_type": "lab_report", "labs": [{"name": "HbA1c", "value": value, "unit": "%"}]}
        if printed_date:
            extracted["date"] = printed_date
        response = Mock()
        response.json.return_value = {
            "raw_ocr_text": f"HbA1c {value} %", "extracted_json": extracted,
            "extracted_json_rules": {"document_type": "lab_report"}, "field_evidence": {}, "status": "ok",
        }
        response.raise_for_status.return_value = None
        with patch("documents.services.pipeline.read_medical_file"), patch(
            "documents.services.pipeline.httpx.Client"
        ) as client_class:
            client = Mock()
            client.__enter__ = Mock(return_value=client)
            client.__exit__ = Mock(return_value=None)
            client.post.return_value = response
            client_class.return_value = client
            extract_document(doc)
        return doc

    def test_undated_report_uploaded_repeatedly_is_flagged_and_never_confirms(self) -> None:
        for day, hour in ((1, 8), (1, 9), (8, 8), (8, 9)):  # twice the same day, then twice a week later
            self._upload_hba1c(datetime(2026, 10, day, hour, tzinfo=timezone.utc), None)
        rows = list(PatientLabResult.objects.filter(patient=self.patient))
        self.assertEqual(len(rows), 2)  # same-day uploads update in place
        self.assertTrue(all(r.raw_payload.get("date_inferred") is True for r in rows))
        status = current_status(self.patient.pk, date(2026, 10, 24))
        self.assertEqual(status["category"], "diabetes_unconfirmed")
        self.assertTrue(status["undated"])

    def test_reprocessing_never_clears_the_inferred_flag(self) -> None:
        self._upload_hba1c(datetime(2026, 10, 1, 8, tzinfo=timezone.utc), None)
        self._upload_hba1c(datetime(2026, 10, 1, 9, tzinfo=timezone.utc), None, value="6.8")
        (row,) = PatientLabResult.objects.filter(patient=self.patient)
        self.assertEqual(row.value, "6.8")
        self.assertTrue(row.raw_payload["date_inferred"])

    def test_reports_with_a_printed_date_are_not_flagged_and_still_confirm(self) -> None:
        self._upload_hba1c(datetime(2026, 10, 20, 8, tzinfo=timezone.utc), "2026-09-01")
        self._upload_hba1c(datetime(2026, 10, 20, 9, tzinfo=timezone.utc), "2026-10-01")
        rows = list(PatientLabResult.objects.filter(patient=self.patient))
        self.assertEqual(len(rows), 2)
        self.assertFalse(any("date_inferred" in r.raw_payload for r in rows))
        status = current_status(self.patient.pk, date(2026, 10, 24))
        self.assertEqual(status["category"], "diabetes_confirmed")
        self.assertFalse(status["undated"])

    def test_same_day_undated_upload_never_overwrites_a_dated_row(self) -> None:
        self._upload_hba1c(datetime(2026, 9, 2, 8, tzinfo=timezone.utc), "2026-09-01", value="7.2")
        self._upload_hba1c(datetime(2026, 10, 20, 8, tzinfo=timezone.utc), "2026-10-20", value="6.0")
        self._upload_hba1c(datetime(2026, 10, 20, 9, tzinfo=timezone.utc), None, value="7.0")
        rows = {r.value: r for r in PatientLabResult.objects.filter(patient=self.patient)}
        self.assertEqual(set(rows), {"7.2", "6.0", "7.0"})
        self.assertNotIn("date_inferred", rows["6.0"].raw_payload)
        self.assertTrue(rows["7.0"].raw_payload["date_inferred"])
        status = current_status(self.patient.pk, date(2026, 10, 24))
        self.assertEqual(status["category"], "diabetes_unconfirmed")

    def test_same_day_dated_upload_never_overwrites_an_undated_row(self) -> None:
        self._upload_hba1c(datetime(2026, 10, 20, 8, tzinfo=timezone.utc), None, value="7.0")
        self._upload_hba1c(datetime(2026, 10, 20, 9, tzinfo=timezone.utc), "2026-10-20", value="6.0")
        rows = {r.value: r for r in PatientLabResult.objects.filter(patient=self.patient)}
        self.assertEqual(set(rows), {"7.0", "6.0"})
        self.assertTrue(rows["7.0"].raw_payload["date_inferred"])
        self.assertNotIn("date_inferred", rows["6.0"].raw_payload)

    def test_same_day_duplicate_undated_upload_still_updates_the_flagged_row(self) -> None:
        self._upload_hba1c(datetime(2026, 10, 20, 8, tzinfo=timezone.utc), None, value="7.0")
        self._upload_hba1c(datetime(2026, 10, 20, 9, tzinfo=timezone.utc), None, value="7.4")
        (row,) = PatientLabResult.objects.filter(patient=self.patient)
        self.assertEqual(row.value, "7.4")
        self.assertTrue(row.raw_payload["date_inferred"])
