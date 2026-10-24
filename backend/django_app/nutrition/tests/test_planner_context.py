from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from coordination.tests.factories import make_patient
from documents.models import MedicalDocument
from monitoring.models import GlucoseReading, PatientLabResult
from nutrition.views import _build_wellness_profile
from users.models import PatientProfile


def days_ago(n: int):
    return timezone.now() - timedelta(days=n)


class PlannerContextTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.doc = MedicalDocument.objects.create(
            patient=self.patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
        )

    def lab(self, name, value, unit, ago):
        return PatientLabResult.objects.create(
            patient=self.patient, source_document=self.doc, test_name=name, value=str(value),
            numeric_value=value, unit=unit, observed_at=days_ago(ago),
        )

    def profile(self, **fields):
        return PatientProfile.objects.create(user=self.patient, **fields)

    def context(self) -> dict:
        return _build_wellness_profile(type(self.patient).objects.get(pk=self.patient.pk), {})

    def test_planner_uses_newer_lab_hba1c(self):
        self.profile(hba1c_level=Decimal("7.0"), glycemic_values_updated_at=days_ago(60))
        self.lab("HbA1c", 6.4, "%", 10)
        self.assertEqual(self.context()["hba1c"], 6.4)

    def test_planner_prefers_newer_profile_value(self):
        self.profile(hba1c_level=Decimal("7.0"), glycemic_values_updated_at=days_ago(5))
        self.lab("HbA1c", 6.4, "%", 30)
        self.assertEqual(self.context()["hba1c"], 7.0)

    def test_undated_profile_value_loses_to_a_lab_value(self):
        self.profile(hba1c_level=Decimal("7.0"), glycemic_values_updated_at=None)
        self.lab("HbA1c", 6.4, "%", 200)
        self.assertEqual(self.context()["hba1c"], 6.4)

    def test_undated_profile_value_is_used_without_a_lab_value(self):
        self.profile(hba1c_level=Decimal("7.0"), glycemic_values_updated_at=None)
        self.assertEqual(self.context()["hba1c"], 7.0)

    def test_planner_hba1c_none_without_data(self):
        self.profile()
        self.assertIsNone(self.context()["hba1c"])

    def test_lab_value_alone_without_a_profile_row(self):
        self.lab("HbA1c", 6.4, "%", 10)
        self.assertEqual(self.context()["hba1c"], 6.4)

    def test_lab_older_than_a_year_is_ignored(self):
        self.lab("HbA1c", 6.4, "%", 400)
        self.assertIsNone(self.context()["hba1c"])

    def test_planner_last_glucose_ignores_labs_and_meter_readings(self):
        self.profile(blood_glucose_level=Decimal("110"), glycemic_values_updated_at=days_ago(60))
        self.lab("Glycemie a jeun", 180, "mg/dL", 1)
        GlucoseReading.objects.create(patient=self.patient, mg_dl=250, measured_at=days_ago(0), context="fasting")
        self.assertEqual(self.context()["last_glucose"], 110.0)
        PatientProfile.objects.update(blood_glucose_level=None)
        self.assertIsNone(self.context()["last_glucose"])

    def test_latest_lab_value_takes_the_newest_result_of_the_kind(self):
        from monitoring.glycemic import Kind
        from monitoring.glycemic_inputs import latest_lab_value

        self.lab("HbA1c", 7.2, "%", 90)
        self.lab("HbA1c", 6.4, "%", 10)
        self.assertEqual(latest_lab_value(self.patient.pk, Kind.HBA1C), 6.4)
        self.assertIsNone(latest_lab_value(self.patient.pk, Kind.FPG))
