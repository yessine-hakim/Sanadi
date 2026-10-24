from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from coordination.tests.factories import link_doctor, make_doctor, make_patient
from documents.models import MedicalDocument
from monitoring.models import PatientLabResult, RiskAssessment
from screening.models import ScreeningResult
from users.models import DoctorProfile, PatientProfile

URL = "/api/v1/monitoring/risk-stratification"
FORBIDDEN_KEYS = {"score", "confidence", "probability", "n_models_used", "delta_score"}


def _verified_doctor():
    doctor = make_doctor()
    DoctorProfile.objects.create(user=doctor, is_verified=True)
    return doctor


def _get(user, **params):
    client = APIClient()
    client.force_authenticate(user)
    return client.get(URL, params)


def _keys(node):
    """Every dict key at any depth; the per-modality `score` inside ai.signals is the one allowed exception."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            if key == "ai" and isinstance(value, dict):
                value = {k: v for k, v in value.items() if k != "signals"}
            yield from _keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from _keys(item)


class RiskStratificationBase(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.doc = MedicalDocument.objects.create(
            patient=self.patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
        )

    def lab(self, name, value, unit, when=None):
        return PatientLabResult.objects.create(
            patient=self.patient, source_document=self.doc, test_name=name, value=str(value),
            numeric_value=value, unit=unit, observed_at=when or timezone.now(),
        )

    def assess(self, tier, *, ago_days=0, **drivers):
        return RiskAssessment.objects.create(
            patient=self.patient, tier=tier, score=0.8, confidence=0.9, drivers=drivers,
            assessed_at=timezone.now() - timedelta(days=ago_days),
        )

    def screen(self, modality, score, *, ago_days=0, risk_label="low"):
        return ScreeningResult.objects.create(
            patient=self.patient, modality=modality, score=score, risk_label=risk_label,
            captured_at=timezone.now() - timedelta(days=ago_days),
        )


class AdaBlockTests(RiskStratificationBase):
    def test_patient_with_no_data_gets_insufficient_not_error(self):
        res = _get(self.patient)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIsNone(body["current"])
        self.assertIsNone(body["previous"])
        self.assertEqual(body["trend"], "first")
        self.assertEqual(body["ai"], {"signals": []})
        self.assertEqual(body["ada"]["category"], "insufficient")
        self.assertEqual(body["ada"]["next_step_key"], "add_tests")
        self.assertEqual(
            set(body["ada"]),
            {"category", "tier", "discordant", "counted", "ignored_profile", "meter_nudge", "screening",
             "diagnosed", "near_cutoff", "undated", "undated_profile_values", "next_step_key"},
        )

    def test_ada_block_for_each_category(self):
        def check(category, step):
            ada = _get(self.patient).json()["ada"]
            self.assertEqual((ada["category"], ada["next_step_key"]), (category, step))

        check("insufficient", "add_tests")
        self.lab("HbA1c", 5.2, "%")
        check("normal", "retest_3_years")
        PatientLabResult.objects.all().delete()
        self.lab("HbA1c", 6.0, "%")
        check("prediabetes", "retest_yearly")
        PatientLabResult.objects.all().delete()
        self.lab("HbA1c", 6.3, "%")
        check("prediabetes", "retest_3_to_6_months")  # near the cut-off: ADA repeats in 3 to 6 months
        PatientLabResult.objects.all().delete()
        self.lab("HbA1c", 6.6, "%")
        check("diabetes_unconfirmed", "repeat_and_see_clinician")
        self.lab("Fasting glucose", 130, "mg/dL")
        check("diabetes_confirmed", "see_clinician")
        profile, _ = PatientProfile.objects.get_or_create(user=self.patient)
        profile.diabetes_diagnosed = True
        profile.save()
        check("known_diabetes", "known_diabetes")

    def test_known_diabetes_flag(self):
        profile, _ = PatientProfile.objects.get_or_create(user=self.patient)
        profile.diabetes_diagnosed = True
        profile.save()
        ada = _get(self.patient).json()["ada"]
        self.assertTrue(ada["diagnosed"])
        self.assertEqual((ada["category"], ada["tier"]), ("known_diabetes", "high"))

    def test_ada_follows_latest_assessment_patient_in_multi_patient_scope(self):
        doctor = _verified_doctor()
        other = make_patient()
        link_doctor(self.patient, doctor)
        link_doctor(other, doctor)
        self.assertIsNone(_get(doctor).json()["ada"])  # several patients, no assessment: no single subject
        self.lab("HbA1c", 6.0, "%")
        self.assess("low")
        body = _get(doctor).json()
        self.assertEqual(body["ada"]["category"], "prediabetes")
        self.assertEqual(body["current"]["patient_id"], self.patient.pk)


class CurrentBlockTests(RiskStratificationBase):
    def test_current_previous_and_trend(self):
        self.assess("low", ago_days=3)
        self.assess("critical", recommendation="See a clinician.", reasons=["a", "b"], override_reason="x")
        body = _get(self.patient).json()
        self.assertEqual(body["trend"], "worsening")
        self.assertEqual(body["previous"]["tier"], "low")
        self.assertEqual(set(body["previous"]), {"tier", "assessed_at"})
        current = body["current"]
        self.assertEqual(
            set(current),
            {"id", "patient_id", "patient_username", "tier", "recommendation", "assessed_at", "relative_time",
             "reasons", "override_reason"},
        )
        self.assertEqual(
            (current["recommendation"], current["reasons"], current["override_reason"]),
            ("See a clinician.", ["a", "b"], "x"),
        )

    def test_trend_first_stable_improving(self):
        self.assess("high", ago_days=3)
        self.assertEqual(_get(self.patient).json()["trend"], "first")
        self.assess("high", ago_days=2)
        self.assertEqual(_get(self.patient).json()["trend"], "stable")
        self.assess("low", ago_days=1)
        self.assertEqual(_get(self.patient).json()["trend"], "improving")

    def test_response_has_no_percentage_fields(self):
        self.assess("low", ago_days=2)
        self.assess("high", recommendation="r", n_models_used=3)
        self.screen("tongue", 0.7)
        self.lab("HbA1c", 6.0, "%")
        body = _get(self.patient).json()
        self.assertTrue(body["current"] and body["previous"] and body["ada"] and body["ai"]["signals"])
        self.assertEqual(FORBIDDEN_KEYS & set(_keys(body)), set())
        # the walk must really catch a leak outside ai.signals
        self.assertEqual({"score"}, FORBIDDEN_KEYS & set(_keys({"current": {"score": 1}})))
        self.assertEqual({"score"}, FORBIDDEN_KEYS & set(_keys({"ai": {"signals": [], "score": 1}})))

    def test_doctor_sees_linked_patient_only(self):
        doctor = _verified_doctor()
        link_doctor(self.patient, doctor)
        stranger = make_patient()
        self.assess("high")
        ok = _get(doctor, patient_id=self.patient.pk)
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["current"]["patient_id"], self.patient.pk)
        self.assertEqual(_get(_verified_doctor(), patient_id=self.patient.pk).status_code, 403)
        self.assertEqual(_get(doctor, patient_id=stranger.pk).status_code, 403)
        empty = _get(_verified_doctor()).json()  # unlinked doctor, no patient asked for: nothing in scope
        self.assertEqual((empty["current"], empty["ada"], empty["ai"]), (None, None, {"signals": []}))


class ScopeAndRobustnessTests(RiskStratificationBase):
    def test_previous_and_trend_never_mix_patients(self):
        doctor = _verified_doctor()
        other = make_patient()
        link_doctor(self.patient, doctor)
        link_doctor(other, doctor)
        RiskAssessment.objects.create(
            patient=other, tier="critical", score=0.9, confidence=0.9, assessed_at=timezone.now() - timedelta(hours=1)
        )
        self.assess("low", ago_days=3)
        self.assess("low")  # newest overall; the second newest row in scope belongs to `other`
        body = _get(doctor).json()
        self.assertEqual(body["current"]["patient_id"], self.patient.pk)
        self.assertEqual(body["previous"]["tier"], "low")
        self.assertEqual(body["trend"], "stable")

    def test_first_assessment_of_a_patient_has_no_previous_even_if_others_exist(self):
        doctor = _verified_doctor()
        other = make_patient()
        link_doctor(self.patient, doctor)
        link_doctor(other, doctor)
        RiskAssessment.objects.create(
            patient=other, tier="critical", score=0.9, confidence=0.9, assessed_at=timezone.now() - timedelta(days=1)
        )
        self.assess("low")
        body = _get(doctor).json()
        self.assertEqual((body["previous"], body["trend"]), (None, "first"))

    def test_unknown_ada_category_falls_back_to_add_tests(self):
        with patch("monitoring.views.current_status", return_value={"category": "brand_new", "near_cutoff": False}):
            res = _get(self.patient)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["ada"]["next_step_key"], "add_tests")


class AiBlockTests(RiskStratificationBase):
    def test_ai_block_lists_latest_signal_per_modality_without_affecting_category(self):
        before = _get(self.patient).json()["ada"]
        self.screen("tongue", 0.2, ago_days=5, risk_label="low")
        self.screen("tongue", 0.9, ago_days=1, risk_label="high")
        self.screen("retinopathy", 0.4, ago_days=2, risk_label="moderate")
        self.screen("fusion", 0.6)
        body = _get(self.patient).json()
        signals = body["ai"]["signals"]
        self.assertEqual(
            [s["label"] for s in signals],
            ["Retinopathy (eye photo)", "Tongue screening", "Voice and tongue screening"],
        )
        tongue = next(s for s in signals if s["modality"] == "tongue")
        self.assertEqual((tongue["score"], tongue["risk_label"]), (0.9, "high"))
        self.assertEqual(set(tongue), {"modality", "label", "score", "risk_label", "captured_at"})
        self.assertEqual(body["ada"], before)
