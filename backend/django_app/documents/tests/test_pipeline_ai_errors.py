from __future__ import annotations

from unittest.mock import Mock, patch

import httpx
from django.contrib.auth import get_user_model
from django.test import TestCase

from documents.models import MedicalDocument
from documents.tasks import process_upload

User = get_user_model()


def _client_returning(response: httpx.Response) -> Mock:
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=None)
    client.post.return_value = response
    return Mock(return_value=client)


class PipelineAiErrorTests(TestCase):
    """A 429/503 from FastAPI is stored as its readable detail, not raw httpx text."""

    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="patient-ai-errors", password="test", role="patient")
        self.doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="scan.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/scan.pdf",
            processing_status=MedicalDocument.ProcessingStatus.PENDING,
        )

    def _run(self, response: httpx.Response) -> MedicalDocument:
        with (
            patch("documents.services.pipeline.read_medical_file", return_value=b"%PDF"),
            patch("documents.services.pipeline.httpx.Client", _client_returning(response)),
            patch("core.ai_tasks.random.uniform", return_value=0),  # a 503 is retried before it is stored
        ):
            process_upload.delay(str(self.doc.pk))
        self.doc.refresh_from_db()
        return self.doc

    @staticmethod
    def _fastapi(code: int, **kw) -> httpx.Response:
        return httpx.Response(code, request=httpx.Request("POST", "http://ai.test/extraction/extract"), **kw)

    def test_quota_429_stores_fastapi_detail(self) -> None:
        doc = self._run(self._fastapi(429, json={"detail": "Daily AI usage limit reached. Try again tomorrow."}))
        self.assertEqual(doc.processing_status, MedicalDocument.ProcessingStatus.FAILED)
        self.assertEqual(doc.error_message, "Daily AI usage limit reached. Try again tomorrow.")

    def test_503_without_json_body_stores_fixed_message(self) -> None:
        doc = self._run(self._fastapi(503, text="upstream down"))
        self.assertEqual(doc.processing_status, MedicalDocument.ProcessingStatus.FAILED)
        self.assertEqual(doc.error_message, "AI service temporarily unavailable.")
