from unittest.mock import call, patch

from celery.exceptions import Retry
from celery.schedules import crontab
from django.conf import settings
from django.core.management import call_command
from django.test import TestCase

from coordination.service import Superseded
from coordination.tasks import digest_all, evaluate_task
from coordination.tests.factories import make_doctor, make_patient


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
