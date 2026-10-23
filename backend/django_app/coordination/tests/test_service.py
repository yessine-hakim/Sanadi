from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from carecircle.models import FamilyUpdate
from clinical.cases import update_case
from clinical.models import CrisisEscalation
from coordination import templates
from coordination.models import CoordinationRun, CoordinationSignal
from coordination.service import Superseded, evaluate
from coordination.tests.factories import link_caregiver, link_doctor, make_caregiver, make_doctor, make_patient
from documents.models import MedicalDocument
from monitoring.models import GlucoseReading, HealthAlert, PatientLabResult, RiskAssessment
from nutrition.models import ExerciseSession
from psychology.models import PsychologyCrisisEvent, PsychologyProfile


def fake_compose(patient_id, urgency, roles, source="llm"):
    return {role: f"{urgency} for {role}" if items else None for role, items in roles.items()}, source


class EvaluateTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.p = make_patient()
        patcher = patch("coordination.service.compose", side_effect=fake_compose)
        self.compose = patcher.start()
        self.addCleanup(patcher.stop)

    def team(self):
        self.doc, self.cg = make_doctor(), make_caregiver()
        link_doctor(self.p, self.doc)
        link_caregiver(self.p, self.cg)

    def crisis(self):
        return PsychologyCrisisEvent.objects.create(patient=self.p, probability=0.9, action_taken="hotline")

    def review(self, at=None):
        PsychologyProfile.objects.update_or_create(user=self.p, defaults={
            "physician_review_required": True, "physician_review_requested_at": at or self.now})

    def adherence_drop(self):
        for _ in range(3):
            ExerciseSession.objects.create(
                patient=self.p, title="Walk", intensity="low", duration_minutes=20,
                scheduled_for=self.now - timedelta(days=1), status="skipped",
            )

    def lab(self):
        doc = MedicalDocument.objects.create(
            patient=self.p, original_filename="a.pdf", mime_type="application/pdf", storage_path="a"
        )
        PatientLabResult.objects.create(
            patient=self.p, source_document=doc, test_name="HbA1c", value="9.1",
            unit="%", reference_range="4-6", is_out_of_range=True,
        )

    def test_crisis_event_messages_everyone_and_escalates(self):
        self.team()
        self.crisis()
        run = evaluate(self.p.pk, "event")
        assert run.status == "sent"
        assert run.composed_by == "llm"
        assert run.messages_sent == 3
        alert = HealthAlert.objects.get(patient=self.p, agent_audience="patient", severity="critical")
        assert alert.title == "Urgent: crisis support"
        assert HealthAlert.objects.filter(patient=self.p, agent_audience="doctor").count() == 1
        assert FamilyUpdate.objects.filter(patient=self.p, caregiver=self.cg, source="agent").count() == 1
        esc = CrisisEscalation.objects.get(patient=self.p)
        assert esc.physician == self.doc
        assert esc.summary == "urgent for doctor"
        assert esc.status == "open"
        assert CoordinationSignal.objects.get(patient=self.p).run == run

    def test_event_run_leaves_notable_for_digest(self):
        RiskAssessment.objects.create(patient=self.p, tier="high", score=0.7, assessed_at=self.now)
        run = evaluate(self.p.pk, "event")
        assert run.status == "nothing_to_send"
        self.compose.assert_not_called()
        signal = CoordinationSignal.objects.get(patient=self.p)
        assert (signal.kind, signal.sent_at) == ("risk_up", None)

    def test_digest_sends_notable_once_per_role(self):
        self.team()
        self.adherence_drop()
        self.lab()
        run = evaluate(self.p.pk, "digest")
        assert run.status == "sent"
        self.compose.assert_called_once()
        alert = HealthAlert.objects.get(patient=self.p, agent_audience="patient")
        assert (alert.title, alert.severity) == ("Daily care summary", "info")
        assert HealthAlert.objects.filter(patient=self.p, agent_audience="doctor").count() == 1
        assert FamilyUpdate.objects.filter(patient=self.p).count() == 1
        assert not CoordinationSignal.objects.filter(sent_at__isnull=True).exists()

    def test_digest_sends_leftover_urgent_separately(self):
        self.crisis()
        self.adherence_drop()
        run = evaluate(self.p.pk, "digest")
        assert self.compose.call_count == 2
        severities = sorted(HealthAlert.objects.filter(patient=self.p).values_list("severity", flat=True))
        assert severities == ["critical", "info"]
        assert run.messages_sent == 2
        assert CrisisEscalation.objects.filter(patient=self.p).count() == 1

    def test_second_run_sends_nothing(self):
        self.crisis()
        evaluate(self.p.pk, "event")
        run = evaluate(self.p.pk, "event")
        self.compose.assert_called_once()
        assert run.status == "nothing_to_send"
        assert CrisisEscalation.objects.filter(patient=self.p).count() == 1

    def test_no_signals_makes_no_http_call(self):
        with patch("coordination.compose.httpx.post") as post:
            run = evaluate(self.p.pk, "digest")
        post.assert_not_called()
        self.compose.assert_not_called()
        assert run.status == "nothing_to_send"
        assert run.finished_at is not None

    def test_crisis_without_care_team_still_escalates(self):
        self.crisis()
        run = evaluate(self.p.pk, "event")
        assert run.messages_sent == 1
        assert HealthAlert.objects.filter(patient=self.p, agent_audience="patient").count() == 1
        assert not HealthAlert.objects.filter(patient=self.p, agent_audience="doctor").exists()
        esc = CrisisEscalation.objects.get(patient=self.p)
        assert esc.physician is None
        assert esc.summary.startswith("A crisis was detected")

    def test_pending_caregiver_is_not_a_recipient(self):
        link_caregiver(self.p, make_caregiver(), status="pending")
        self.crisis()
        evaluate(self.p.pk, "event")
        assert not FamilyUpdate.objects.filter(patient=self.p).exists()
        assert self.compose.call_args.args[2]["caregiver"] is None

    def test_template_source_is_recorded(self):
        self.compose.side_effect = lambda *a: fake_compose(*a, source="template")
        self.crisis()
        assert evaluate(self.p.pk, "event").composed_by == "template"

    def test_llm_crisis_text_gets_the_safety_line(self):
        self.crisis()
        evaluate(self.p.pk, "event")
        message = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
        assert message == "urgent for patient " + templates.TEXT[("crisis", "patient")] + " " + templates.TEXT[("no_doctor", "patient")]

    def test_template_crisis_text_has_the_safety_line_once(self):
        self.compose.side_effect = lambda *a: (templates.render(a[1], a[2]), "template")
        self.crisis()
        evaluate(self.p.pk, "event")
        message = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
        assert message.count(templates.TEXT[("crisis", "patient")]) == 1

    def test_finished_at_is_after_started_at(self):
        self.crisis()
        run = evaluate(self.p.pk, "event", now=self.now - timedelta(hours=1))
        assert run.finished_at >= run.started_at

    def test_concurrent_send_is_superseded(self):
        self.crisis()

        def other_run_wins(*args):
            CoordinationSignal.objects.update(sent_at=timezone.now())
            return fake_compose(*args)

        self.compose.side_effect = other_run_wins
        with self.assertRaises(Superseded):
            evaluate(self.p.pk, "event")
        run = CoordinationRun.objects.latest("started_at")
        assert run.status == "superseded"
        assert run.finished_at is not None
        assert HealthAlert.objects.filter(patient=self.p).count() == 0
        assert not CrisisEscalation.objects.exists()

    def test_detector_error_marks_run_failed(self):
        with patch("coordination.service.detect_all", side_effect=RuntimeError("secret detail")):
            with self.assertRaises(RuntimeError):
                evaluate(self.p.pk, "event")
        run = CoordinationRun.objects.get(patient=self.p)
        assert (run.status, run.error) == ("failed", "RuntimeError")

    def test_write_error_rolls_back_and_marks_failed(self):
        self.team()
        self.crisis()
        with patch("coordination.service.FamilyUpdate.objects.create", side_effect=ValueError):
            with self.assertRaises(ValueError):
                evaluate(self.p.pk, "event")
        run = CoordinationRun.objects.get(patient=self.p)
        assert (run.status, run.error) == ("failed", "ValueError")
        assert not HealthAlert.objects.exists()
        assert CoordinationSignal.objects.get(patient=self.p).sent_at is None

    def test_crisis_case_links_event_and_run(self):
        self.team(); event = self.crisis()
        run = evaluate(self.p.pk, "event")
        esc = CrisisEscalation.objects.get(patient=self.p)
        assert (esc.kind, esc.crisis_event_id, esc.run_id) == ("crisis", event.id, run.pk)
        assert set(HealthAlert.objects.filter(patient=self.p).values_list("run_id", flat=True)) == {run.pk}

    def test_review_request_opens_review_case_without_caregiver(self):
        self.team(); self.review()
        evaluate(self.p.pk, "event")
        esc = CrisisEscalation.objects.get(patient=self.p)
        assert (esc.kind, esc.crisis_event_id, esc.physician) == ("review_requested", None, self.doc)
        assert not FamilyUpdate.objects.filter(patient=self.p).exists()
        assert HealthAlert.objects.get(patient=self.p, agent_audience="patient").title == "Urgent: clinician review requested"

    def test_new_request_time_opens_new_case(self):
        self.review(self.now - timedelta(days=2)); evaluate(self.p.pk, "event")
        self.review(self.now); evaluate(self.p.pk, "event")
        assert CrisisEscalation.objects.filter(patient=self.p, kind="review_requested").count() == 2

    def test_review_after_last_case_closed_reopens_and_relocks(self):
        # The close cleared the lock before the newer request was evaluated; the request time alone is the signal.
        self.team(); self.review(self.now - timedelta(days=1)); evaluate(self.p.pk, "event")
        update_case(CrisisEscalation.objects.get(patient=self.p).pk, self.doc, "closed", "ok")
        assert not PsychologyProfile.objects.get(user=self.p).physician_review_required
        PsychologyProfile.objects.filter(user=self.p).update(physician_review_requested_at=self.now)
        evaluate(self.p.pk, "event")
        assert CrisisEscalation.objects.filter(patient=self.p, kind="review_requested", status="open").count() == 1
        assert PsychologyProfile.objects.get(user=self.p).physician_review_required

    def test_crisis_after_lock_cleared_relocks(self):
        PsychologyProfile.objects.create(user=self.p, physician_review_required=False)
        self.crisis(); evaluate(self.p.pk, "event")
        assert CrisisEscalation.objects.filter(patient=self.p, kind="crisis", status="open").exists()
        assert PsychologyProfile.objects.get(user=self.p).physician_review_required

    def test_no_doctor_line_for_crisis_and_review_only(self):
        self.crisis(); evaluate(self.p.pk, "event")
        msg = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
        assert msg.endswith(templates.TEXT[("no_doctor", "patient")])
        other = make_patient()
        PsychologyProfile.objects.create(
            user=other, physician_review_required=True, physician_review_requested_at=self.now)
        evaluate(other.pk, "event")
        msg = HealthAlert.objects.get(patient=other, agent_audience="patient").message
        assert msg.endswith(templates.TEXT[("no_doctor", "patient")])

    def test_no_doctor_line_appears_once_in_template_text(self):
        self.compose.side_effect = lambda *a: (templates.render(a[1], a[2]), "template")
        self.crisis(); evaluate(self.p.pk, "event")
        msg = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
        assert msg.count(templates.TEXT[("no_doctor", "patient")]) == 1

    def test_no_doctor_line_absent_when_doctor_linked(self):
        self.team(); self.crisis(); evaluate(self.p.pk, "event")
        msg = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
        assert templates.TEXT[("no_doctor", "patient")] not in msg

    def test_no_doctor_line_absent_for_risk_critical(self):
        RiskAssessment.objects.create(patient=self.p, tier="critical", score=0.9, assessed_at=self.now)
        evaluate(self.p.pk, "event")
        msg = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
        assert templates.TEXT[("no_doctor", "patient")] not in msg

    def test_recent_severe_low_alerts_patient_doctor_and_caregiver(self):
        self.team()
        GlucoseReading.objects.create(patient=self.p, mg_dl=50, measured_at=self.now - timedelta(minutes=30))
        run = evaluate(self.p.pk, "event")
        assert run.status == "sent" and run.messages_sent == 3
        alert = HealthAlert.objects.get(patient=self.p, agent_audience="patient")
        assert (alert.severity, alert.title) == ("critical", "Urgent: very low glucose reading")
        assert HealthAlert.objects.filter(patient=self.p, agent_audience="doctor", severity="critical").exists()
        assert FamilyUpdate.objects.filter(patient=self.p, caregiver=self.cg, source="agent").count() == 1
        assert not CrisisEscalation.objects.filter(patient=self.p).exists()

    def test_template_text_has_no_values(self):
        self.team()
        self.compose.side_effect = lambda *a: (templates.render(a[1], a[2]), "template")
        GlucoseReading.objects.create(patient=self.p, mg_dl=50, measured_at=self.now - timedelta(minutes=30))
        evaluate(self.p.pk, "event")
        for text in (
            HealthAlert.objects.get(patient=self.p, agent_audience="patient").message,
            FamilyUpdate.objects.get(patient=self.p).summary,
        ):
            assert "50" not in text

    def low_reading(self):
        GlucoseReading.objects.create(patient=self.p, mg_dl=50, measured_at=self.now - timedelta(minutes=30))

    def test_llm_low_message_without_the_action_line_gets_it_once(self):
        self.team()
        self.low_reading()
        line = templates.TEXT[("glucose_low", "patient")]
        evaluate(self.p.pk, "event")
        patient = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
        assert patient == f"urgent for patient {line}" and patient.count(line) == 1
        doctor = HealthAlert.objects.get(patient=self.p, agent_audience="doctor").message
        assert doctor == "urgent for doctor"
        assert FamilyUpdate.objects.get(patient=self.p).summary == "urgent for caregiver"

    def test_llm_low_message_that_has_the_line_is_unchanged(self):
        line = templates.TEXT[("glucose_low", "patient")]
        self.compose.side_effect = lambda pid, urgency, roles: ({"patient": f"Careful. {line}", "doctor": None, "caregiver": None}, "llm")
        self.low_reading()
        evaluate(self.p.pk, "event")
        assert HealthAlert.objects.get(patient=self.p, agent_audience="patient").message == f"Careful. {line}"

    def test_template_low_message_is_not_duplicated(self):
        self.compose.side_effect = lambda *a: (templates.render(a[1], a[2]), "template")
        self.low_reading()
        evaluate(self.p.pk, "event")
        line = templates.TEXT[("glucose_low", "patient")]
        assert HealthAlert.objects.get(patient=self.p, agent_audience="patient").message == line

    def test_high_glucose_waits_for_the_digest(self):
        GlucoseReading.objects.bulk_create(
            GlucoseReading(patient=self.p, mg_dl=300 if i < 3 else 120, measured_at=self.now - timedelta(hours=i + 1))
            for i in range(20)
        )
        assert evaluate(self.p.pk, "event").status == "nothing_to_send"
        assert evaluate(self.p.pk, "digest").status == "sent"
        assert HealthAlert.objects.get(patient=self.p, agent_audience="patient").severity == "info"
