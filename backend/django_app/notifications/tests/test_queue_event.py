from django.test import TestCase

from coordination.tests.factories import make_caregiver, make_doctor, make_patient
from notifications.models import EmailNotification
from notifications.outbox import queue_event


class QueueEventTests(TestCase):
    def setUp(self):
        self.p, self.d = make_patient(), make_doctor()

    def queue(self):
        return queue_event(
            event_key="appt:1:booked", title_key="visit_booked",
            recipients=[("patient", self.p), ("doctor", self.d)],
            link_paths={"doctor": "dashboard/appointments"},
        )

    def test_writes_one_row_per_recipient(self):
        self.assertEqual(self.queue(), 2)
        row = EmailNotification.objects.get(recipient=self.d)
        self.assertEqual(
            (row.event_key, row.link_path, row.required, row.run_id, row.audience, row.title_key),
            ("appt:1:booked", "dashboard/appointments", False, None, "doctor", "visit_booked"),
        )
        self.assertEqual(EmailNotification.objects.get(recipient=self.p).link_path, "")

    def test_skips_blank_email_and_opted_out(self):
        blank, off = make_patient(email=""), make_caregiver(email_notifications=False)
        n = queue_event(event_key="update:1", title_key="family_update",
                        recipients=[("patient", blank), ("caregiver", off)])
        self.assertEqual(n, 0)
        self.assertFalse(EmailNotification.objects.exists())

    def test_same_event_twice_creates_nothing_new(self):
        self.queue()
        self.assertEqual(self.queue(), 0)
        self.assertEqual(EmailNotification.objects.count(), 2)

    def test_language_is_recipient_preferred_language(self):
        fr = make_patient(preferred_language="fr")
        queue_event(event_key="update:2", title_key="family_update", recipients=[("patient", fr)])
        self.assertEqual(EmailNotification.objects.get(recipient=fr).language, "fr")
