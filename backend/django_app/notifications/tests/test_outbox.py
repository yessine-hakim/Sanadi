from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from coordination.models import CoordinationSignal
from coordination.service import Superseded, evaluate
from coordination.tests.factories import link_caregiver, link_doctor, make_caregiver, make_doctor, make_patient
from documents.models import MedicalDocument
from monitoring.models import GlucoseReading, PatientLabResult
from notifications.models import EmailNotification
from psychology.models import PsychologyCrisisEvent


def fake_compose(patient_id, urgency, roles, source="llm"):
    return {role: f"{urgency} for {role}" if items else None for role, items in roles.items()}, source


class OutboxTests(TestCase):
    def setUp(self):
        self.p = make_patient()
        self.d1, self.d2, self.cg = make_doctor(), make_doctor(), make_caregiver()
        link_doctor(self.p, self.d1)
        link_doctor(self.p, self.d2)
        link_caregiver(self.p, self.cg)
        patcher = patch("coordination.service.compose", side_effect=fake_compose)
        patcher.start()
        self.addCleanup(patcher.stop)

    def crisis(self):
        PsychologyCrisisEvent.objects.create(patient=self.p, probability=0.9, action_taken="hotline")

    def low_glucose(self):
        GlucoseReading.objects.create(patient=self.p, mg_dl=40, measured_at=timezone.now() - timedelta(hours=1))

    def lab(self):
        doc = MedicalDocument.objects.create(
            patient=self.p, original_filename="a.pdf", mime_type="application/pdf", storage_path="a"
        )
        PatientLabResult.objects.create(
            patient=self.p, source_document=doc, test_name="HbA1c", value="9.1",
            unit="%", reference_range="4-6", is_out_of_range=True,
        )

    def rows(self):
        return {(r.recipient_id, r.title_key): r for r in EmailNotification.objects.all()}

    def test_urgent_crisis_creates_rows_for_patient_doctors_and_caregiver(self):
        self.crisis()
        evaluate(self.p.pk, "event")
        rows = self.rows()
        assert set(rows) == {(u.pk, "crisis") for u in (self.p, self.d1, self.d2, self.cg)}
        assert rows[(self.p.pk, "crisis")].audience == "patient"
        assert rows[(self.cg.pk, "crisis")].audience == "caregiver"
        assert all(r.status == "pending" for r in rows.values())

    def test_missing_email_or_switch_off_gets_no_row(self):
        self.crisis()
        self.p.email = ""
        self.p.save()
        self.cg.email_notifications = False
        self.cg.save()
        evaluate(self.p.pk, "event")
        assert set(self.rows()) == {(self.d1.pk, "crisis"), (self.d2.pk, "crisis")}

    def test_doctor_switch_off_still_gets_case_rows_but_not_others(self):
        self.d1.email_notifications = False
        self.d1.save()
        self.crisis()
        evaluate(self.p.pk, "event")
        assert self.rows()[(self.d1.pk, "crisis")].required is True
        assert self.rows()[(self.d2.pk, "crisis")].required is True
        EmailNotification.objects.all().delete()
        self.low_glucose()
        evaluate(self.p.pk, "event")
        assert (self.d1.pk, "glucose_low") not in self.rows()
        assert (self.d2.pk, "glucose_low") in self.rows()

    def test_doctor_without_email_never_gets_a_row(self):
        self.d1.email = ""
        self.d1.save()
        self.crisis()
        evaluate(self.p.pk, "event")
        assert not EmailNotification.objects.filter(recipient=self.d1).exists()

    def test_digest_gives_one_row_per_person_and_none_without_message(self):
        self.lab()
        evaluate(self.p.pk, "digest")
        assert set(self.rows()) == {(u.pk, "digest") for u in (self.p, self.d1, self.d2)}

    def test_language_snapshot(self):
        self.p.preferred_language = "ar"
        self.p.save()
        self.crisis()
        evaluate(self.p.pk, "event")
        assert self.rows()[(self.p.pk, "crisis")].language == "ar"

    def test_superseded_run_leaves_no_rows(self):
        self.crisis()
        def other_run_wins(*args):
            CoordinationSignal.objects.update(sent_at=timezone.now())
            return fake_compose(*args)

        with patch("coordination.service.compose", side_effect=other_run_wins):
            with self.assertRaises(Superseded):
                evaluate(self.p.pk, "event")
        assert not EmailNotification.objects.exists()

    def test_sender_is_queued_on_commit(self):
        self.crisis()
        with patch("notifications.tasks.send_pending.delay") as delay:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                evaluate(self.p.pk, "event")
            assert len(callbacks) == 1
            callbacks[0]()
            delay.assert_called_once_with()
