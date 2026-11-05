from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import TestCase

from coordination.models import CoordinationRun
from coordination.tests.factories import make_patient
from notifications.models import EmailNotification
from users.models import User


class NotificationModelTests(TestCase):
    def test_user_defaults(self):
        u = User.objects.create_user("p1", password="x")
        self.assertEqual((u.preferred_language, u.email_notifications), ("en", True))

    def test_email_notification_defaults(self):
        u = make_patient()
        row = EmailNotification.objects.create(recipient=u, audience="patient", title_key="crisis", language="fr")
        self.assertEqual((row.status, row.attempts, row.required, row.sent_at), ("pending", 0, False, None))

    def test_one_row_per_run_recipient_and_title(self):
        u = make_patient()
        run = CoordinationRun.objects.create(patient=u, reason="event")
        kw = dict(recipient=u, audience="patient", title_key="crisis", language="en", run=run)
        EmailNotification.objects.create(**kw)
        with self.assertRaises(IntegrityError), transaction.atomic():
            EmailNotification.objects.create(**kw)

    def test_email_timeout_is_set(self):
        self.assertEqual(settings.EMAIL_TIMEOUT, 10)
