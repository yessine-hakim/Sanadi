from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from coordination.tests.factories import make_patient
from documents.models import MedicalDocument
from monitoring.models import GlucoseReading, PatientLabResult
from monitoring.sync import sync_profile
from users.models import PatientProfile


class SyncProfileTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.profile = PatientProfile.objects.create(user=self.patient)
        self.doc = MedicalDocument.objects.create(
            patient=self.patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
        )

    def lab(self, value, unit, observed_at, name="HbA1c"):
        return PatientLabResult.objects.create(
            patient=self.patient,
            source_document=self.doc,
            test_name=name,
            value=str(value),
            numeric_value=value,
            unit=unit,
            observed_at=observed_at,
        )

    def reading(self, mg_dl, context, hours_ago=0):
        return GlucoseReading.objects.create(
            patient=self.patient,
            mg_dl=mg_dl,
            context=context,
            measured_at=timezone.now() - timedelta(hours=hours_ago),
        )

    def reload(self):
        self.profile.refresh_from_db()
        return self.profile

    def test_newest_observation_wins_over_upload_order(self):
        self.lab(7.0, "%", datetime(2026, 6, 1, tzinfo=dt_timezone.utc))
        self.lab(8.1, "%", datetime(2026, 1, 1, tzinfo=dt_timezone.utc))  # uploaded later, observed earlier
        sync_profile(self.patient.id)
        self.assertEqual(self.reload().hba1c_level, Decimal("7.00"))

    def test_mmol_per_mol_is_converted(self):
        self.lab(48, "mmol/mol", datetime(2026, 6, 1, tzinfo=dt_timezone.utc))
        sync_profile(self.patient.id)
        self.assertEqual(self.reload().hba1c_level, Decimal("6.54"))

    def test_implausible_or_other_labs_leave_profile_alone(self):
        PatientProfile.objects.filter(pk=self.profile.pk).update(hba1c_level=Decimal("6.10"))
        self.lab(99, "%", timezone.now())  # out of range
        self.lab(5.5, "mmol/L", timezone.now(), name="Glucose")
        sync_profile(self.patient.id)
        self.assertEqual(self.reload().hba1c_level, Decimal("6.10"))

    def test_fasting_reading_sets_glucose_and_other_contexts_do_not(self):
        self.reading(105, "fasting", hours_ago=2)
        self.reading(200, "after_meal", hours_ago=0)
        sync_profile(self.patient.id)
        self.assertEqual(self.reload().blood_glucose_level, 105)

    def test_newest_fasting_reading_wins(self):
        self.reading(130, "fasting", hours_ago=30)
        self.reading(95, "fasting", hours_ago=1)
        sync_profile(self.patient.id)
        self.assertEqual(self.reload().blood_glucose_level, 95)

    def test_nothing_is_written_when_values_already_match(self):
        self.reading(105, "fasting")
        PatientProfile.objects.filter(pk=self.profile.pk).update(blood_glucose_level=105)
        with self.assertNumQueries(3):  # profile, labs, fasting reading; no UPDATE
            sync_profile(self.patient.id)

    def test_patient_without_profile_does_not_raise_or_create_one(self):
        other = make_patient()
        sync_profile(other.id)
        self.assertFalse(PatientProfile.objects.filter(user=other).exists())

    def test_flags_gate_each_field_and_defaults_sync_both(self):
        self.lab(7.0, "%", datetime(2026, 6, 1, tzinfo=dt_timezone.utc))
        self.reading(105, "fasting")
        sync_profile(self.patient.id, hba1c=False)
        profile = self.reload()
        self.assertEqual((profile.hba1c_level, profile.blood_glucose_level), (None, 105))
        PatientProfile.objects.filter(pk=self.profile.pk).update(blood_glucose_level=None)
        sync_profile(self.patient.id, glucose=False)
        profile = self.reload()
        self.assertEqual((profile.hba1c_level, profile.blood_glucose_level), (Decimal("7.00"), None))
        PatientProfile.objects.filter(pk=self.profile.pk).update(hba1c_level=None)
        sync_profile(self.patient.id)
        profile = self.reload()
        self.assertEqual((profile.hba1c_level, profile.blood_glucose_level), (Decimal("7.00"), 105))


class GlucoseCreateSyncTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        PatientProfile.objects.create(user=self.patient)
        self.client = APIClient()
        self.client.force_authenticate(self.patient)

    def test_fasting_post_updates_profile_but_after_meal_does_not(self):
        self.client.post("/api/v1/glucose", {"mg_dl": 200, "context": "after_meal"}, format="json")
        self.assertIsNone(PatientProfile.objects.get(user=self.patient).blood_glucose_level)
        self.client.post("/api/v1/glucose", {"mg_dl": 105, "context": "fasting"}, format="json")
        self.assertEqual(PatientProfile.objects.get(user=self.patient).blood_glucose_level, 105)

    def test_fasting_post_leaves_a_hand_entered_hba1c_alone(self):
        profile = PatientProfile.objects.get(user=self.patient)
        PatientProfile.objects.filter(pk=profile.pk).update(hba1c_level=Decimal("9.00"))
        doc = MedicalDocument.objects.create(
            patient=self.patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
        )
        PatientLabResult.objects.create(
            patient=self.patient,
            source_document=doc,
            test_name="HbA1c",
            value="7.0",
            numeric_value=7.0,
            unit="%",
            observed_at=timezone.now(),
        )
        self.client.post("/api/v1/glucose", {"mg_dl": 105, "context": "fasting"}, format="json")
        profile.refresh_from_db()
        self.assertEqual((profile.hba1c_level, profile.blood_glucose_level), (Decimal("9.00"), 105))


class GlucoseDeleteSyncTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.profile = PatientProfile.objects.create(user=self.patient)
        self.client = APIClient()
        self.client.force_authenticate(self.patient)

    def reading(self, mg_dl, context="fasting", hours_ago=0):
        return GlucoseReading.objects.create(
            patient=self.patient,
            mg_dl=mg_dl,
            context=context,
            measured_at=timezone.now() - timedelta(hours=hours_ago),
        )

    def glucose_after_delete(self, row):
        self.assertEqual(self.client.delete(f"/api/v1/glucose/{row.pk}").status_code, 204)
        self.profile.refresh_from_db()
        return self.profile.blood_glucose_level

    def test_deleting_the_only_fasting_typo_clears_the_profile(self):
        row = self.reading(450)
        PatientProfile.objects.filter(pk=self.profile.pk).update(blood_glucose_level=450)
        self.assertIsNone(self.glucose_after_delete(row))

    def test_a_different_hand_typed_value_is_kept(self):
        row = self.reading(450)
        PatientProfile.objects.filter(pk=self.profile.pk).update(blood_glucose_level=120)
        self.assertEqual(self.glucose_after_delete(row), 120)

    def test_remaining_fasting_reading_takes_over(self):
        self.reading(95, hours_ago=30)
        row = self.reading(450)
        PatientProfile.objects.filter(pk=self.profile.pk).update(blood_glucose_level=450)
        self.assertEqual(self.glucose_after_delete(row), 95)

    def test_deleting_a_non_fasting_reading_leaves_the_profile_alone(self):
        row = self.reading(450, context="after_meal")
        PatientProfile.objects.filter(pk=self.profile.pk).update(blood_glucose_level=450)
        self.assertEqual(self.glucose_after_delete(row), 450)
