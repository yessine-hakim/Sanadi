from unittest.mock import Mock

from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from consent.permissions import HasAIConsent
from consent.testing import grant_all
from coordination.tests.factories import make_doctor, make_patient
from documents.views import DocumentListCreateView
from monitoring.views import RefreshRiskView
from nutrition.views import WellnessPlanGenerateView, WellnessPlanRegenerateDayView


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

    def test_has_ai_consent_lets_doctor_through(self):
        req = Mock(method="POST", user=make_doctor())
        self.assertTrue(HasAIConsent().has_permission(req, None))
