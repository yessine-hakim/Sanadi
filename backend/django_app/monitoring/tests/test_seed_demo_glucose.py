from datetime import timedelta
from decimal import Decimal

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone

from coordination.detectors import detect_glucose_high
from coordination.tests.factories import make_patient
from monitoring.glucose import summarize
from monitoring.labs import build_trends
from monitoring.models import GlucoseReading, PatientLabResult


def trend(patient, analyte):
    labs = PatientLabResult.objects.filter(patient=patient)
    return next((a for a in build_trends(labs)["analytes"] if a["analyte"] == analyte), None)


class SeedDemoGlucoseTests(TestCase):
    def setUp(self):
        self.p1, self.p2, self.p3 = (make_patient(username=f"patient.synthetic.{i}") for i in (1, 2, 3))

    def test_patient_1_monitor_readings_with_a_recent_low(self):
        call_command("seed_demo_glucose")
        rows = GlucoseReading.objects.filter(patient=self.p1)
        self.assertAlmostEqual(rows.count(), 2880, delta=10)
        self.assertTrue(rows.filter(mg_dl__lt=54, measured_at__gte=timezone.now() - timedelta(hours=24)).exists())
        pct = summarize(list(rows.values_list("mg_dl", flat=True)))["pct_in_range"]
        self.assertTrue(65 <= pct <= 85, pct)
        self.assertEqual(rows.exclude(source="demo").count(), 0)

    def test_patient_2_meets_the_glucose_high_rule(self):
        call_command("seed_demo_glucose")
        now = timezone.now()
        self.assertEqual(len(detect_glucose_high(self.p2, now - timedelta(days=7), now)), 1)
        self.assertFalse(GlucoseReading.objects.filter(patient=self.p2, mg_dl__lt=54).exists())

    def test_patient_3_hba1c_falls_and_nothing_is_skipped(self):
        call_command("seed_demo_glucose")
        self.assertEqual(trend(self.p3, "hba1c")["direction"], "down")
        self.assertEqual(build_trends(PatientLabResult.objects.filter(patient=self.p3))["skipped"], 0)
        for analyte in ("egfr", "creatinine", "triglycerides"):
            self.assertIsNotNone(trend(self.p3, analyte), analyte)

    def test_patient_2_ldl_is_converted_from_g_per_l_and_hba1c_rises(self):
        call_command("seed_demo_glucose")
        ldl = trend(self.p2, "ldl")
        self.assertIsNotNone(ldl)
        self.assertTrue(10 <= ldl["latest"] <= 500)
        self.assertEqual(trend(self.p2, "hba1c")["direction"], "up")
        self.assertEqual(build_trends(PatientLabResult.objects.filter(patient=self.p2))["skipped"], 0)
        self.assertTrue(PatientLabResult.objects.filter(patient=self.p2, unit="mmol/mol").exists())

    def test_rerun_keeps_the_same_counts(self):
        call_command("seed_demo_glucose")
        counts = (GlucoseReading.objects.count(), PatientLabResult.objects.count())
        call_command("seed_demo_glucose")
        self.assertEqual((GlucoseReading.objects.count(), PatientLabResult.objects.count()), counts)

    def test_rerun_keeps_manual_readings(self):
        call_command("seed_demo_glucose")
        GlucoseReading.objects.create(
            patient=self.p1, mg_dl=111, measured_at=timezone.now() - timedelta(days=2, minutes=7), source="manual"
        )
        call_command("seed_demo_glucose")
        self.assertEqual(GlucoseReading.objects.filter(patient=self.p1, source="manual").count(), 1)

    def test_profile_is_created_and_synced(self):
        call_command("seed_demo_glucose")
        profile = self.p3.patient_profile
        newest = max(PatientLabResult.objects.filter(patient=self.p3, test_name__icontains="hba1c"), key=lambda r: r.observed_at)
        self.assertEqual(profile.hba1c_level, Decimal(str(newest.numeric_value)))
        self.assertEqual(profile.diabetes_type, "Type 2")

    def test_missing_users_raise(self):
        self.p2.delete()
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_demo_glucose")
        self.assertIn("generate_synthetic_datasets", str(ctx.exception))
        self.assertIn("patient.synthetic.2", str(ctx.exception))
