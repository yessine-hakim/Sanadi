import smtplib
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.mail import EmailMessage
from django.test import TestCase, override_settings

from coordination.tests.factories import make_patient
from notifications import tasks
from notifications.models import EmailNotification
from notifications.tasks import send_pending

ADDRESS = "amina@example.com"


def make_row(user=None, **kw):
    if user is None:
        user = make_patient()
        user.email = ADDRESS
        user.save()
    kw.setdefault("audience", "patient")
    kw.setdefault("title_key", "glucose_low")
    kw.setdefault("language", "en")
    return EmailNotification.objects.create(recipient=user, **kw)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SendPendingTests(TestCase):
    def test_pending_rows_are_sent_once(self):
        rows = [make_row(), make_row(title_key="digest")]
        self.assertEqual(send_pending(), 2)
        self.assertEqual(len(mail.outbox), 2)
        for r in rows:
            r.refresh_from_db()
            self.assertEqual(r.status, "sent")
            self.assertIsNotNone(r.sent_at)
        self.assertEqual(send_pending(), 0)
        self.assertEqual(len(mail.outbox), 2)

    def test_backend_error_counts_attempts_then_fails(self):
        row = make_row()
        with mock.patch.object(EmailMessage, "send", side_effect=smtplib.SMTPException):
            for expected in (1, 2, 3, 4):
                self.assertEqual(send_pending(), 0)
                row.refresh_from_db()
                self.assertEqual((row.attempts, row.status), (expected, "pending"))
            send_pending()
        row.refresh_from_db()
        self.assertEqual((row.attempts, row.status, row.last_error), (5, "failed", "SMTPException"))

    def test_rows_at_five_attempts_are_not_picked(self):
        make_row(attempts=5)
        self.assertEqual(send_pending(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_emptied_address_is_failed_no_address(self):
        row = make_row()
        row.recipient.email = ""
        row.recipient.save()
        self.assertEqual(send_pending(), 0)
        row.refresh_from_db()
        self.assertEqual((row.status, row.last_error), ("failed", "no_address"))
        self.assertEqual(len(mail.outbox), 0)

    def test_opted_out_after_queueing_is_not_sent(self):
        patient = make_row()
        patient.recipient.email_notifications = False
        patient.recipient.save()
        doctor_user = make_patient()
        doctor_user.email, doctor_user.email_notifications = "doc@example.com", False
        doctor_user.save()
        doctor = make_row(doctor_user, audience="doctor", required=True)
        self.assertEqual(send_pending(), 1)
        patient.refresh_from_db()
        doctor.refresh_from_db()
        self.assertEqual((patient.status, patient.last_error), ("failed", "opted_out"))
        self.assertEqual(doctor.status, "sent")
        self.assertEqual(len(mail.outbox), 1)

    def test_row_claimed_by_another_run_is_skipped(self):
        row = make_row()
        real = tasks._claim

        def claimed_elsewhere(pk):
            EmailNotification.objects.filter(pk=pk).update(status="sent")
            return real(pk)

        with mock.patch.object(tasks, "_claim", claimed_elsewhere):
            self.assertEqual(send_pending(), 0)
        self.assertEqual(len(mail.outbox), 0)
        row.refresh_from_db()
        self.assertEqual(row.status, "sent")

    def test_at_most_fifty_per_run(self):
        user = make_patient()
        user.email = ADDRESS
        user.save()
        for i in range(55):
            make_row(user, title_key=f"k{i}")
        with mock.patch.object(tasks, "build_message", return_value=EmailMessage("s", "b", to=[ADDRESS], headers={"Message-ID": "<x@test>"})):
            self.assertEqual(send_pending(), 50)

    def test_logs_hold_no_address_or_title(self):
        make_row()
        with self.assertLogs("notifications", level="INFO") as ok:
            send_pending()
        make_row()
        with mock.patch.object(EmailMessage, "send", side_effect=smtplib.SMTPException), self.assertLogs(
            "notifications", level="INFO"
        ) as bad:
            send_pending()
        text = "\n".join(ok.output + bad.output)
        self.assertIn("SMTPException", text)
        for secret in (ADDRESS, "amina", "glucose", "Sanadi:"):
            self.assertNotIn(secret, text)

    def test_beat_entry(self):
        self.assertEqual(settings.CELERY_BEAT_SCHEDULE["email-sweep"]["task"], "notifications.send_pending")
