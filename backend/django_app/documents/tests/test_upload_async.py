from __future__ import annotations

import tempfile
from unittest.mock import Mock, patch

import httpx
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from kombu.exceptions import OperationalError
from rest_framework.test import APIRequestFactory, force_authenticate

from consent.testing import grant_all
from documents.models import MedicalDocument
from documents.tasks import process_upload
from documents.views import DocumentDetailView, DocumentListCreateView

User = get_user_model()

_OK = {
    "raw_ocr_text": "text",
    "extracted_json": {"document_type": "unknown"},
    "extracted_json_rules": {},
    "field_evidence": {},
}


def _client(post: Mock) -> Mock:
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=None)
    client.post = post
    return Mock(return_value=client)


def _ok_response() -> Mock:
    response = Mock()
    response.json.return_value = _OK
    response.raise_for_status.return_value = None
    return response


def _status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://ai.test/extraction/extract")
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(code, request=req))


@override_settings(AI_SERVICE_URL="http://ai.test")
class UploadAsyncTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="async-pat", password="x", role="patient")
        grant_all(self.patient)
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="scan.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/scan.pdf",
            processing_status=MedicalDocument.ProcessingStatus.PENDING,
        )
        patcher = patch("documents.services.pipeline.read_medical_file", return_value=b"%PDF")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _upload(self, content_type: str = "application/pdf"):
        request = APIRequestFactory().post(
            "/documents",
            {"patient_id": self.patient.pk, "file": SimpleUploadedFile("a.pdf", b"%PDF-1", content_type=content_type)},
            format="multipart",
        )
        force_authenticate(request, user=self.patient)
        return DocumentListCreateView.as_view()(request)

    def test_upload_returns_202_and_enqueues_after_commit(self) -> None:
        with tempfile.TemporaryDirectory() as docs, override_settings(DOCUMENTS_ROOT=docs):
            with (
                patch.object(process_upload, "delay") as delay,
                self.captureOnCommitCallbacks(execute=False) as callbacks,
            ):
                response = self._upload()
                delay.assert_not_called()
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.data["processing_status"], "pending")
            self.assertEqual(len(callbacks), 1)
            with patch.object(process_upload, "delay") as delay:
                callbacks[0]()
            delay.assert_called_once_with(response.data["id"])

    def test_task_completes_document(self) -> None:
        with patch("documents.services.pipeline.httpx.Client", _client(Mock(return_value=_ok_response()))):
            process_upload.delay(str(self.doc.pk))
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.processing_status, MedicalDocument.ProcessingStatus.COMPLETED)
        self.assertEqual(self.doc.extracted_json, _OK["extracted_json"])

    def test_task_twice_is_noop(self) -> None:
        post = Mock(return_value=_ok_response())
        with patch("documents.services.pipeline.httpx.Client", _client(post)):
            process_upload.delay(str(self.doc.pk))
            process_upload.delay(str(self.doc.pk))
        self.assertEqual(post.call_count, 1)

    def test_permanent_ai_error_fails_with_reason(self) -> None:
        bad = Mock()
        bad.raise_for_status.side_effect = _status_error(422)
        with patch("documents.services.pipeline.httpx.Client", _client(Mock(return_value=bad))):
            process_upload.delay(str(self.doc.pk))
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.processing_status, MedicalDocument.ProcessingStatus.FAILED)
        self.assertEqual(self.doc.error_message, "AI extraction failed (HTTP 422)")
        self.assertNotIn("ai.test", self.doc.error_message)  # the internal URL never reaches the user

    def test_non_http_error_stores_fixed_message(self) -> None:
        post = Mock(side_effect=ValueError("bad body from http://ai.test/extraction/extract"))
        with patch("documents.services.pipeline.httpx.Client", _client(post)):
            process_upload.delay(str(self.doc.pk))
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.processing_status, MedicalDocument.ProcessingStatus.FAILED)
        self.assertEqual(self.doc.error_message, "AI extraction failed.")

    def test_detail_exposes_error_message_of_failed_document(self) -> None:
        self.doc.processing_status = MedicalDocument.ProcessingStatus.FAILED
        self.doc.error_message = "AI extraction failed (HTTP 422)"
        self.doc.save()
        request = APIRequestFactory().get(f"/documents/{self.doc.pk}")
        force_authenticate(request, user=self.patient)
        response = DocumentDetailView.as_view()(request, pk=self.doc.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["error_message"], "AI extraction failed (HTTP 422)")

    def test_detail_hides_legacy_raw_error_with_internal_url(self) -> None:
        self.doc.processing_status = MedicalDocument.ProcessingStatus.FAILED
        self.doc.error_message = "Client error '422' for url 'http://ai.internal:8001/extraction/extract'"
        self.doc.save()
        request = APIRequestFactory().get(f"/documents/{self.doc.pk}")
        force_authenticate(request, user=self.patient)
        response = DocumentDetailView.as_view()(request, pk=self.doc.pk)
        self.assertEqual(response.data["error_message"], "AI extraction failed.")

    def test_transient_error_retries_then_fails(self) -> None:
        post = Mock(side_effect=httpx.ConnectError("refused"))
        with (
            patch("documents.services.pipeline.httpx.Client", _client(post)),
            patch("core.ai_tasks.random.uniform", return_value=0),
        ):
            process_upload.delay(str(self.doc.pk))
        self.assertEqual(post.call_count, 4)  # 1 try + 3 retries
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.processing_status, MedicalDocument.ProcessingStatus.FAILED)
        self.assertTrue(self.doc.error_message)
        self.assertNotIn("Traceback", self.doc.error_message)

    def test_bad_mime_still_400(self) -> None:
        MedicalDocument.objects.all().delete()
        response = self._upload(content_type="application/x-msdownload")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(MedicalDocument.objects.count(), 0)

    def test_broker_down_still_202(self) -> None:
        with tempfile.TemporaryDirectory() as docs, override_settings(DOCUMENTS_ROOT=docs):
            with (
                patch.object(process_upload, "delay", side_effect=OperationalError("redis down")),
                self.assertLogs("core.ai_tasks", "ERROR"),
                self.captureOnCommitCallbacks(execute=True),
            ):
                response = self._upload()
        self.assertEqual(response.status_code, 202)
        doc = MedicalDocument.objects.get(pk=response.data["id"])
        self.assertEqual(doc.processing_status, MedicalDocument.ProcessingStatus.PENDING)
