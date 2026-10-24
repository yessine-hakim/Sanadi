from datetime import date, datetime
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from coordination.tests.factories import make_patient
from documents.models import MedicalDocument
from monitoring.glycemic_service import current_status, refresh_glycemic_status
from monitoring.models import GlucoseReading, GlycemicStatus, PatientLabResult
from users.models import PatientProfile

TRIGGER = "monitoring.glycemic_service.trigger_fusion_refresh"
TODAY = date(2026, 10, 24)


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


class ServiceBase(TestCase):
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


class RefreshTests(ServiceBase):
    def test_refresh_creates_then_updates_row(self):
        with patch(TRIGGER) as trigger, self.captureOnCommitCallbacks(execute=True):
            row = refresh_glycemic_status(self.patient.pk)
            self.assertEqual((row.category, row.tier), ("insufficient", "low"))
            self.lab("HbA1c", 6.6, "%")
            row = refresh_glycemic_status(self.patient.pk)
        self.assertEqual(GlycemicStatus.objects.filter(patient=self.patient).count(), 1)
        self.assertEqual((row.category, row.tier), ("diabetes_unconfirmed", "high"))
        self.assertEqual(row.evidence["counted"][0]["kind"], "hba1c")
        self.assertEqual(trigger.call_count, 2)
        trigger.assert_called_with(self.patient.pk)

    def test_refresh_failure_never_raises(self):
        with patch("monitoring.risk_refresh.httpx.post", side_effect=ConnectionError("down")):
            with self.captureOnCommitCallbacks(execute=True):
                row = refresh_glycemic_status(self.patient.pk)
        self.assertEqual(row.category, "insufficient")

    def test_current_status_shape(self):
        self.lab("HbA1c", 6.0, "%", when=timezone.make_aware(datetime(2026, 10, 1, 8)))
        status = current_status(self.patient.pk, TODAY)
        self.assertEqual(
            set(status),
            {"category", "tier", "discordant", "counted", "ignored_profile", "meter_nudge", "screening", "diagnosed",
             "near_cutoff", "undated", "undated_profile_values"},
        )
        self.assertEqual(status["category"], "prediabetes")
        self.assertEqual(
            status["counted"],
            [{"kind": "hba1c", "value": 6.0, "on": "2026-10-01", "source": "lab", "band": "prediabetes",
              "dated": True}],
        )

    def test_undated_is_true_only_when_a_counted_result_has_no_test_date(self):
        self.lab("HbA1c", 6.6, "%", when=timezone.make_aware(datetime(2026, 10, 1, 8)))
        self.assertFalse(current_status(self.patient.pk, TODAY)["undated"])
        PatientLabResult.objects.create(
            patient=self.patient, source_document=self.doc, test_name="HbA1c", value="6.7", numeric_value=6.7, unit="%"
        )
        status = current_status(self.patient.pk, timezone.localdate())
        self.assertTrue(status["undated"])
        self.assertEqual(status["category"], "diabetes_unconfirmed")

    def test_flag_true_when_profile_values_have_no_timestamp(self):
        self.assertFalse(current_status(self.patient.pk, TODAY)["undated_profile_values"])  # no profile row
        profile = PatientProfile.objects.create(user=self.patient, hba1c_level=6.0)
        self.assertTrue(current_status(self.patient.pk, TODAY)["undated_profile_values"])
        profile.hba1c_level = None
        profile.blood_glucose_level = 130
        profile.blood_glucose_context = "random"
        profile.save()
        self.assertFalse(current_status(self.patient.pk, TODAY)["undated_profile_values"])  # random glucose never counts
        profile.blood_glucose_context = "fasting"
        profile.save()
        self.assertTrue(current_status(self.patient.pk, TODAY)["undated_profile_values"])

    def test_flag_false_after_values_are_resaved(self):
        PatientProfile.objects.create(
            user=self.patient, hba1c_level=6.0, glycemic_values_updated_at=timezone.make_aware(datetime(2026, 10, 1, 8))
        )
        self.assertFalse(current_status(self.patient.pk, TODAY)["undated_profile_values"])

    def test_pipeline_fallback_reuploads_read_as_unconfirmed_and_undated(self):
        for uploaded in (datetime(2026, 10, 1, 8), datetime(2026, 10, 8, 8)):
            doc = MedicalDocument.objects.create(
                patient=self.patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
            )
            MedicalDocument.objects.filter(pk=doc.pk).update(created_at=timezone.make_aware(uploaded))
            doc.refresh_from_db()
            PatientLabResult.objects.create(
                patient=self.patient, source_document=doc, test_name="HbA1c", value="6.6", numeric_value=6.6,
                unit="%", observed_at=doc.created_at,
            )
        status = current_status(self.patient.pk, TODAY)
        self.assertEqual(status["category"], "diabetes_unconfirmed")
        self.assertTrue(status["undated"])

    def test_dated_normal_and_undated_diabetes_on_one_date_is_unconfirmed_and_undated(self):
        when = timezone.make_aware(datetime(2026, 10, 1, 8))
        self.lab("HbA1c", 5.4, "%", when=when)
        row = PatientLabResult.objects.create(
            patient=self.patient, source_document=self.doc, test_name="HbA1c", value="6.9", numeric_value=6.9, unit="%"
        )
        PatientLabResult.objects.filter(pk=row.pk).update(created_at=when)  # undated, so it falls back to the same day
        status = current_status(self.patient.pk, TODAY)
        self.assertEqual(status["category"], "diabetes_unconfirmed")
        self.assertTrue(status["undated"])
        self.assertEqual(sorted(e["dated"] for e in status["counted"]), [False, True])

    def test_ignored_profile_entries_carry_their_band(self):
        PatientProfile.objects.create(
            user=self.patient, hba1c_level=7.0, glycemic_values_updated_at=timezone.make_aware(datetime(2026, 9, 1, 8))
        )
        self.lab("HbA1c", 5.4, "%", when=timezone.make_aware(datetime(2026, 10, 1, 8)))
        status = current_status(self.patient.pk, TODAY)
        self.assertEqual([e["band"] for e in status["counted"]], ["normal"])
        self.assertEqual([e["band"] for e in status["ignored_profile"]], ["diabetes"])
        self.assertFalse(status["meter_nudge"])
        self.assertFalse(status["near_cutoff"])

    def test_near_cutoff_when_a_counted_result_is_at_the_top_of_prediabetes(self):
        self.lab("HbA1c", 5.9, "%", when=timezone.make_aware(datetime(2026, 9, 1, 8)))
        self.lab("Fasting glucose", 121, "mg/dL", when=timezone.make_aware(datetime(2026, 10, 1, 8)))
        status = current_status(self.patient.pk, TODAY)
        self.assertEqual((status["category"], status["near_cutoff"]), ("prediabetes", True))

    def test_glucose_log_write_does_not_change_status(self):
        with patch(TRIGGER) as trigger, self.captureOnCommitCallbacks(execute=True):
            refresh_glycemic_status(self.patient.pk)
        with patch(TRIGGER) as trigger, self.captureOnCommitCallbacks(execute=True):
            before = GlycemicStatus.objects.get(patient=self.patient)
            res = _client(self.patient).post(
                "/api/v1/glucose", {"mg_dl": 180, "context": "fasting"}, format="json"
            )
        self.assertEqual(res.status_code, 201)
        trigger.assert_not_called()
        after = GlycemicStatus.objects.get(patient=self.patient)
        self.assertEqual((after.category, after.computed_at), (before.category, before.computed_at))
        self.assertEqual(GlucoseReading.objects.count(), 1)


class ProfilePatchHookTests(ServiceBase):
    def test_profile_patch_triggers_refresh_when_glycemic_field_changes_only(self):
        PatientProfile.objects.create(user=self.patient)
        client = _client(self.patient)
        with patch("documents.views.refresh_glycemic_status") as refresh:
            self.assertEqual(client.patch("/api/v1/users/me", {"allergies": "nuts"}, format="json").status_code, 200)
            refresh.assert_not_called()
            self.assertEqual(client.patch("/api/v1/users/me", {"hba1c_level": 6.8}, format="json").status_code, 200)
            refresh.assert_called_once_with(self.patient.pk)
            refresh.reset_mock()
            self.assertEqual(client.patch("/api/v1/users/me", {"diabetes_diagnosed": True}, format="json").status_code, 200)
            refresh.assert_called_once_with(self.patient.pk)

    def test_status_error_does_not_fail_a_saved_profile_patch(self):
        PatientProfile.objects.create(user=self.patient)
        with patch("documents.views.refresh_glycemic_status", side_effect=RuntimeError("boom")):
            res = _client(self.patient).patch("/api/v1/users/me", {"hba1c_level": 6.8}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(float(PatientProfile.objects.get(user=self.patient).hba1c_level), 6.8)
