from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from core.schema_testing import assert_conforms
from documents.api_schemas import DocumentListResponseSerializer, MeSerializer
from documents.models import MedicalDocument
from documents.serializers import MedicalDocumentSerializer
from documents.views import DocumentDetailView, DocumentListCreateView, MeView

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

    def test_list_conforms(self):
        response = self._get(DocumentListCreateView, f"/documents?patient_id={self.patient.pk}", self.patient)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, DocumentListResponseSerializer, response.data)
        self.assertEqual(response.data["total"], 1)

    def test_detail_conforms(self):
        response = self._get(DocumentDetailView, f"/documents/{self.doc.pk}", self.patient, pk=self.doc.pk)
        self.assertEqual(response.status_code, 200)
        assert_conforms(self, MedicalDocumentSerializer, response.data)
