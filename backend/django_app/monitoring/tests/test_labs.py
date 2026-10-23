from datetime import timedelta

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from coordination.tests.factories import link_doctor, make_doctor, make_patient
from core.schema_testing import assert_conforms
from documents.models import MedicalDocument
from monitoring.api_schemas import LabTrendsResponseSerializer
from monitoring.labs import build_trends, canonicalize
from monitoring.models import PatientLabResult
from users.models import DoctorProfile

URL = "/api/v1/lab-trends"


class CanonicalizeTests(SimpleTestCase):
    def check(self, args, analyte, value):
        got = canonicalize(*args)
        self.assertIsNotNone(got, args)
        self.assertEqual(got[0], analyte, args)
        self.assertAlmostEqual(got[1], value, delta=0.02, msg=str(args))

    def test_hba1c(self):
        self.check(("HbA1c", 48, "mmol/mol"), "hba1c", 6.54)
        self.check(("Hémoglobine glyquée", 7.2, "%"), "hba1c", 7.2)
        self.check(("HbA1c", 7.1, None), "hba1c", 7.1)
        self.check(("Glycated hemoglobin", 7.1, "%"), "hba1c", 7.1)

    def test_glucose(self):
        self.check(("Glycémie à jeun", 1.05, "g/L"), "glucose", 105.0)
        self.check(("Glycémie", 5.5, "mmol/L"), "glucose", 99.1)
        self.check(("Glucose", 99, "mg/dL"), "glucose", 99.0)

    def test_creatinine(self):
        self.check(("Créatinine", 88.4, "µmol/L"), "creatinine", 1.0)
        self.check(("Creatinine", 88.4, "umol/l"), "creatinine", 1.0)
        self.check(("Créatininémie", 10, "mg/L"), "creatinine", 1.0)

    def test_lipids(self):
        self.check(("LDL-C", 2.6, "mmol/L"), "ldl", 100.54)
        self.check(("LDL cholestérol", 1.30, "g/L"), "ldl", 130.0)
        self.check(("HDL Cholesterol", 50, "mg/dL"), "hdl", 50.0)
        self.check(("Cholestérol total", 5.0, "mmol/L"), "total_cholesterol", 193.35)
        self.check(("Triglycérides", 1.5, "g/L"), "triglycerides", 150.0)
        self.check(("Total cholesterol", 200, "mg/dL"), "total_cholesterol", 200.0)
        self.check(("Triglycerides", 1.7, "mmol/L"), "triglycerides", 150.57)

    def test_kidney(self):
        self.check(("eGFR (CKD-EPI)", 72, "mL/min/1.73m²"), "egfr", 72.0)
        self.check(("DFG estimé", 72, "mL/min/1.73 m2"), "egfr", 72.0)
        self.check(("Albumine/Créatinine urinaire", 3.4, "mg/mmol"), "uacr", 30.06)
        self.check(("uACR", 25, "mg/g"), "uacr", 25.0)

    def test_rejected(self):
        for args in (
            ("Creatinine", 1.0, None),  # a missing unit is only assumed for HbA1c
            ("HbA1c", 48, "%"),  # out of range after conversion
            ("Glucose urinaire", 0.5, "g/L"),
            ("Urine glucose", 100, "mg/dL"),
            ("Glycémie", 5.5, "mg/L"),  # unknown unit for this analyte
            ("Glycémie", 5.5, "furlongs"),
            ("Vitamin D", 30, "ng/mL"),
            ("HbA1c", None, "%"),
            ("HbA1c", float("nan"), "%"),
            ("Cholestérol non HDL", 130, "mg/dL"),  # not HDL
            ("Rapport LDL/HDL", 2.1, "mg/dL"),
            ("Créatinine urinaire", 10, "mmol/L"),
            ("Clairance de la créatinine", 90, "mL/min"),
            ("Urinary glucose", 500, "mg/dL"),
            ("Glucose, urinary", 500, "mg/dL"),
            ("U-Glucose", 300, "mg/dL"),
            ("Urinary creatinine", 12, "mg/dL"),
            ("Créatininurie", 12, "mg/dL"),
            ("Albumine glyquée", 14, "%"),
            ("Glycated albumin", 15, "%"),
            ("VLDL cholestérol", 0.5, "g/L"),
            ("NonHDL cholesterol", 130, "mg/dL"),
        ):
            self.assertIsNone(canonicalize(*args), args)


def _doc(patient):
    return MedicalDocument.objects.create(
        patient=patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
    )


def _lab(patient, doc, name, value, unit, days_ago):
    return PatientLabResult.objects.create(
        patient=patient,
        source_document=doc,
        test_name=name,
        value=str(value),
        numeric_value=value,
        unit=unit,
        observed_at=timezone.now() - timedelta(days=days_ago),
    )


class BuildTrendsTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.doc = _doc(self.patient)

    def trends(self):
        return build_trends(PatientLabResult.objects.filter(patient=self.patient))

    def only(self):
        analytes = self.trends()["analytes"]
        self.assertEqual(len(analytes), 1)
        return analytes[0]

    def test_series_oldest_first_and_down_within_target(self):
        _lab(self.patient, self.doc, "HbA1c", 6.8, "%", 10)
        _lab(self.patient, self.doc, "HbA1c", 7.4, "%", 100)
        a = self.only()
        self.assertEqual([p["value"] for p in a["series"]], [7.4, 6.8])
        self.assertEqual((a["analyte"], a["unit"], a["latest"]), ("hba1c", "%", 6.8))
        self.assertEqual((a["direction"], a["target_status"]), ("down", "within"))
        self.assertEqual(a["series"][0]["source_document_id"], str(self.doc.pk))

    def test_flat_single_point_and_above(self):
        _lab(self.patient, self.doc, "HbA1c", 7.0, "%", 100)
        _lab(self.patient, self.doc, "HbA1c", 7.1, "%", 10)
        self.assertEqual(self.only()["direction"], "flat")
        PatientLabResult.objects.all().delete()
        _lab(self.patient, self.doc, "HbA1c", 7.0, "%", 10)
        a = self.only()
        self.assertEqual((a["direction"], a["target_status"]), (None, "above"))

    def test_egfr_below_and_no_target(self):
        _lab(self.patient, self.doc, "eGFR", 45, "mL/min/1.73m2", 10)
        _lab(self.patient, self.doc, "Glucose", 99, "mg/dL", 10)
        by = {a["analyte"]: a for a in self.trends()["analytes"]}
        self.assertEqual(by["egfr"]["target_status"], "below")
        self.assertIsNone(by["glucose"]["target_status"])

    def test_units_mix_in_one_series(self):
        _lab(self.patient, self.doc, "Glycémie", 1.00, "g/L", 20)
        _lab(self.patient, self.doc, "Glycémie", 5.55, "mmol/L", 10)
        self.assertEqual([round(p["value"]) for p in self.only()["series"]], [100, 100])

    def test_skipped_counts_known_analytes_only(self):
        _lab(self.patient, self.doc, "HbA1c", 7.0, "%", 10)
        _lab(self.patient, self.doc, "Creatinine", 1.0, None, 10)  # no unit
        _lab(self.patient, self.doc, "HbA1c", 48, "%", 5)  # implausible
        _lab(self.patient, self.doc, "Vitamin D", 30, "ng/mL", 5)  # not tracked, not counted
        PatientLabResult.objects.create(  # no numeric value, ignored
            patient=self.patient, source_document=self.doc, test_name="HbA1c", value="n/a"
        )
        out = self.trends()
        self.assertEqual(out["skipped"], 2)
        self.assertEqual([a["analyte"] for a in out["analytes"]], ["hba1c"])

    def test_date_falls_back_to_created_at_and_series_capped(self):
        PatientLabResult.objects.create(
            patient=self.patient, source_document=self.doc, test_name="HbA1c", value="7", numeric_value=7, unit="%"
        )
        self.assertIsNotNone(self.only()["series"][0]["observed_at"])
        for i in range(70):
            _lab(self.patient, self.doc, "HbA1c", 6 + i / 100, "%", i + 1)
        series = self.only()["series"]
        self.assertEqual(len(series), 60)
        self.assertEqual(series[-1]["value"], 7)  # the fallback row (created now) is the newest


class DualUnitDedupTests(TestCase):
    """A report printing "7,6 % (60 mmol/mol)" is stored as two rows; the series keeps one point per report and day."""

    def setUp(self):
        self.patient = make_patient()
        self.doc = _doc(self.patient)
        self.day1 = timezone.now() - timedelta(days=200)
        self.day2 = timezone.now() - timedelta(days=10)

    def add(self, name, value, unit, at, doc=None):
        return PatientLabResult.objects.create(
            patient=self.patient,
            source_document=doc or self.doc,
            test_name=name,
            value=str(value),
            numeric_value=value,
            unit=unit,
            observed_at=at,
        )

    def by_analyte(self):
        out = build_trends(PatientLabResult.objects.filter(patient=self.patient))
        return {a["analyte"]: a for a in out["analytes"]}, out["skipped"]

    def test_two_reports_each_with_both_units_rise_is_up(self):
        doc2 = _doc(self.patient)
        self.add("HbA1c", 48, "mmol/mol", self.day1)  # inserted first: the % row must still win
        self.add("HbA1c", 6.5, "%", self.day1)
        self.add("HbA1c", 7.6, "%", self.day2, doc2)
        self.add("HbA1c", 60, "mmol/mol", self.day2, doc2)
        a = self.by_analyte()[0]["hba1c"]
        self.assertEqual([p["value"] for p in a["series"]], [6.5, 7.6])
        self.assertEqual((a["latest"], a["direction"]), (7.6, "up"))

    def test_one_report_with_both_rows_is_one_point(self):
        self.add("HbA1c", 7.6, "%", self.day1)
        self.add("HbA1c", 60, "mmol/mol", self.day1)
        a = self.by_analyte()[0]["hba1c"]
        self.assertEqual([p["value"] for p in a["series"]], [7.6])
        self.assertIsNone(a["direction"])

    def test_without_a_canonical_row_the_lowest_id_wins(self):
        self.add("Glycémie", 5.55, "mmol/L", self.day1)
        self.add("Glycémie", 1.00, "g/L", self.day1)
        a = self.by_analyte()[0]["glucose"]
        self.assertEqual([round(p["value"]) for p in a["series"]], [100])

    def test_two_dates_in_one_document_stay_two_points(self):
        self.add("HbA1c", 6.5, "%", self.day1)
        self.add("HbA1c", 7.6, "%", self.day2)
        self.assertEqual(len(self.by_analyte()[0]["hba1c"]["series"]), 2)

    def test_other_analytes_are_unaffected_and_skipped_ignores_deduplicated_rows(self):
        self.add("HbA1c", 7.6, "%", self.day1)
        self.add("HbA1c", 60, "mmol/mol", self.day1)
        self.add("Glucose", 99, "mg/dL", self.day1)
        self.add("Creatinine", 1.0, None, self.day1)  # unusable
        by, skipped = self.by_analyte()
        self.assertEqual(len(by["hba1c"]["series"]), 1)
        self.assertEqual(len(by["glucose"]["series"]), 1)
        self.assertEqual(skipped, 1)


class LabTrendsViewTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.doctor = make_doctor()
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)

    def get(self, user, **params):
        client = APIClient()
        client.force_authenticate(user)
        return client.get(URL, params)

    def test_patient_get_conforms(self):
        _lab(self.patient, _doc(self.patient), "HbA1c", 7.2, "%", 3)
        res = self.get(self.patient)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["analytes"][0]["analyte"], "hba1c")
        assert_conforms(self, LabTrendsResponseSerializer, res.json())

    def test_empty_response(self):
        self.assertEqual(self.get(self.patient).json(), {"analytes": [], "skipped": 0})

    def test_doctor_with_two_patients_must_pick_one(self):
        link_doctor(self.patient, self.doctor)
        other = make_patient()
        link_doctor(other, self.doctor)
        self.assertEqual(self.get(self.doctor).status_code, 400)
        _lab(other, _doc(other), "HbA1c", 6.0, "%", 1)
        res = self.get(self.doctor, patient_id=other.pk)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["analytes"][0]["latest"], 6.0)

    def test_unlinked_doctor_is_403(self):
        self.assertEqual(self.get(self.doctor, patient_id=self.patient.pk).status_code, 403)
