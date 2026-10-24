from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from consent.testing import grant_all
from documents.models import MedicalDocument
from documents.views import DocumentListCreateView

User = get_user_model()


class UploadErrorTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="pat", password="x", role="patient")
        grant_all(self.patient)

    def _upload(self, content_type: str = "application/pdf"):
        request = APIRequestFactory().post(
            "/documents",
            {"patient_id": self.patient.pk, "file": SimpleUploadedFile("a.pdf", b"%PDF-1", content_type=content_type)},
            format="multipart",
        )
        force_authenticate(request, user=self.patient)
        return DocumentListCreateView.as_view()(request)

    def test_unsupported_type_is_400_and_leaves_no_record(self) -> None:
        response = self._upload(content_type="application/x-msdownload")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(MedicalDocument.objects.count(), 0)

    def test_unexpected_failure_hides_the_exception_text(self) -> None:
        with patch("documents.views.store_upload", side_effect=RuntimeError("db password is hunter2")):
            response = self._upload()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.data["detail"], "Upload failed.")
