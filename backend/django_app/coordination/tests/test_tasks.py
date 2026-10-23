from datetime import timedelta
from unittest.mock import call, patch

from celery.exceptions import Retry
from celery.schedules import crontab
from django.conf import settings
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from coordination.models import CoordinationSignal
from coordination.service import Superseded
from coordination.tasks import digest_all, evaluate_task, urgent_sweep
from coordination.tests.factories import make_doctor, make_patient
from monitoring.models import GlucoseReading
from psychology.models import PsychologyCrisisEvent, PsychologyProfile


class TaskTests(TestCase):
    def test_superseded_retries_after_60s(self):
        with (
            patch("coordination.tasks.service.evaluate", side_effect=Superseded) as evaluate,
            patch.object(evaluate_task, "retry", return_value=Retry()) as retry,
            self.assertRaises(Retry),
        ):
            evaluate_task(7, "event")
        evaluate.assert_called_once_with(7, "event")
        retry.assert_called_once_with(countdown=60)

    def test_digest_all_enqueues_each_active_patient(self):
        a, b = make_patient(), make_patient()
        make_patient(is_active=False)
        make_doctor()
        with patch("coordination.tasks.evaluate_task.delay") as delay:
            assert digest_all() == 2
        assert sorted(delay.call_args_list) == sorted([call(a.pk, "digest"), call(b.pk, "digest")])

    @patch("coordination.tasks.evaluate_task.delay")
    def test_sweep_enqueues_unsent_crisis_and_review(self, delay):
        a, b, c = make_patient(), make_patient(), make_patient()
        PsychologyCrisisEvent.objects.create(patient=a, probability=0.9, action_taken="x")
        PsychologyProfile.objects.create(
            user=b, physician_review_required=True, physician_review_requested_at=timezone.now()
        )
        PsychologyProfile.objects.create(user=c)  # no request time
        assert urgent_sweep() == 2
        assert sorted(call.args for call in delay.call_args_list) == sorted([(a.pk, "event"), (b.pk, "event")])

    @patch("coordination.tasks.evaluate_task.delay")
    def test_sweep_enqueues_unsent_review_even_when_lock_cleared(self, delay):
        p = make_patient()
        PsychologyProfile.objects.create(user=p, physician_review_requested_at=timezone.now())
        assert urgent_sweep() == 1
        delay.assert_called_once_with(p.pk, "event")

    @patch("coordination.tasks.evaluate_task.delay")
    def test_sweep_skips_sent_acknowledged_and_old(self, delay):
        p = make_patient()
        sent = PsychologyCrisisEvent.objects.create(patient=p, probability=0.9, action_taken="x")
        CoordinationSignal.objects.create(
            patient=p, kind="crisis", level="urgent", key=str(sent.id), sent_at=timezone.now()
        )
        PsychologyCrisisEvent.objects.create(
            patient=p, probability=0.9, action_taken="x", acknowledged_at=timezone.now()
        )
        old = PsychologyCrisisEvent.objects.create(patient=p, probability=0.9, action_taken="x")
        PsychologyCrisisEvent.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=8))
        assert urgent_sweep() == 0
        delay.assert_not_called()

    @patch("coordination.tasks.evaluate_task.delay")
    def test_sweep_skips_review_already_sent_and_dedupes_patient(self, delay):
        p, q = make_patient(), make_patient()
        requested = timezone.now()
        profile = PsychologyProfile.objects.create(user=p, physician_review_requested_at=requested)  # unlocked
        CoordinationSignal.objects.create(
            patient=p, kind="review_requested", level="urgent",
            key=profile.physician_review_requested_at.isoformat(), sent_at=timezone.now(),
        )
        PsychologyCrisisEvent.objects.create(patient=q, probability=0.9, action_taken="x")
        PsychologyCrisisEvent.objects.create(patient=q, probability=0.8, action_taken="y")
        assert urgent_sweep() == 1
        delay.assert_called_once_with(q.pk, "event")

    @patch("coordination.tasks.evaluate_task.delay")
    def test_sweep_enqueues_unsent_recent_low_only(self, delay):
        a, b, c, d = make_patient(), make_patient(), make_patient(), make_patient()
        now = timezone.now()
        GlucoseReading.objects.create(patient=a, mg_dl=50, measured_at=now - timedelta(hours=1))
        sent = GlucoseReading.objects.create(patient=b, mg_dl=50, measured_at=now - timedelta(hours=1))
        CoordinationSignal.objects.create(
            patient=b, kind="glucose_low", level="urgent",
            key=timezone.localtime(sent.measured_at).strftime("%Y-%m-%dT%H"), sent_at=now,
        )
        GlucoseReading.objects.create(patient=c, mg_dl=54, measured_at=now - timedelta(hours=1))
        GlucoseReading.objects.create(patient=d, mg_dl=50, measured_at=now - timedelta(hours=30))
        assert urgent_sweep() == 1
        delay.assert_called_once_with(a.pk, "event")

    def test_sweep_is_scheduled_every_five_minutes(self):
        entry = settings.CELERY_BEAT_SCHEDULE["urgent-sweep"]
        assert entry["task"] == "coordination.urgent_sweep"
        assert entry["schedule"] == crontab(minute="*/5")

    def test_beat_schedule_has_daily_digest(self):
        entry = settings.CELERY_BEAT_SCHEDULE["care-digest-daily"]
        assert entry["task"] == "coordination.digest_all"
        assert entry["schedule"] == crontab(hour=8, minute=0)


class CommandTests(TestCase):
    def test_command_one_patient(self):
        with patch("coordination.management.commands.run_care_digest.evaluate_task.delay") as delay:
            call_command("run_care_digest", "--patient", "5")
        delay.assert_called_once_with(5, "digest")

    def test_command_all(self):
        with patch("coordination.management.commands.run_care_digest.digest_all.delay") as delay:
            call_command("run_care_digest")
        delay.assert_called_once_with()
