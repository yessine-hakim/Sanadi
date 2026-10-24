import tempfile
from unittest.mock import Mock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from consent.permissions import ConsentRequired, HasAIConsent
from consent.testing import grant_all
from coordination.tests.factories import link_doctor, make_caregiver, make_doctor, make_patient
from documents.tasks import process_upload
from documents.views import DocumentListCreateView
from monitoring.views import RefreshRiskView
from nutrition.views import WellnessPlanGenerateView, WellnessPlanRegenerateDayView
from users.models import DoctorProfile


class HasAIConsentTests(TestCase):
    def test_has_ai_consent_refuses_patient_views(self):
        patient = make_patient()
        f = APIRequestFactory()
        cases = [
            (DocumentListCreateView, {}),
            (WellnessPlanGenerateView, {}),
            (WellnessPlanRegenerateDayView, {"pk": 1}),
            (RefreshRiskView, {}),
        ]
        for view, kw in cases:
            with self.subTest(view=view.__name__):
                req = f.post("/x", {}, format="json")
                force_authenticate(req, user=patient)
                r = view.as_view()(req, **kw)
                self.assertEqual(r.status_code, 403)
                self.assertEqual(r.data["detail"], "consent_required")
                self.assertEqual(r.data["missing"], ["ai_processing"])

    def test_documents_get_is_not_gated(self):
        patient = make_patient()
        req = APIRequestFactory().get("/documents", {"patient_id": patient.pk})
        force_authenticate(req, user=patient)
        self.assertEqual(DocumentListCreateView.as_view()(req).status_code, 200)

    def test_granted_patient_passes(self):
        patient = make_patient()
        grant_all(patient)
        req = Mock(method="POST", user=patient)
        self.assertTrue(HasAIConsent().has_permission(req, None))

    def test_professionals_need_terms(self):
        for user in (make_doctor(), make_caregiver()):
            with self.subTest(role=user.role):
                with self.assertRaises(ConsentRequired) as cm:
                    HasAIConsent().has_permission(Mock(method="POST", user=user), None)
                self.assertEqual(cm.exception.detail["detail"], "consent_required")
                self.assertEqual(cm.exception.detail["missing"], ["professional_terms"])
                grant_all(user)
                self.assertTrue(HasAIConsent().has_permission(Mock(method="POST", user=user), None))

    def test_superuser_passes(self):
        req = Mock(method="POST", user=make_patient(is_superuser=True))
        self.assertTrue(HasAIConsent().has_permission(req, None))

    def test_doctor_upload_needs_patient_consent(self):
        patient, doctor = make_patient(), make_doctor()
        DoctorProfile.objects.create(user=doctor, is_verified=True)
        link_doctor(patient, doctor)
        grant_all(doctor)

        def upload():
            req = APIRequestFactory().post(
                "/documents",
                {"patient_id": patient.pk, "file": SimpleUploadedFile("a.pdf", b"%PDF-1", content_type="application/pdf")},
                format="multipart",
            )
            force_authenticate(req, user=doctor)
            return DocumentListCreateView.as_view()(req)

        r = upload()
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.data, {"detail": "consent_required", "missing": ["ai_processing"]})
        grant_all(patient)
        with tempfile.TemporaryDirectory() as docs, override_settings(DOCUMENTS_ROOT=docs):
            with patch.object(process_upload, "delay"):
                self.assertEqual(upload().status_code, 202)
