from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from carecircle import notify
from carecircle.models import Appointment, FamilyUpdate
from coordination.tests.factories import link_caregiver, link_doctor, make_caregiver, make_doctor, make_patient
from notifications.models import EmailNotification


class NotifyTests(TestCase):
    def setUp(self):
        self.p, self.d = make_patient(), make_doctor()
        self.c1, self.c2, self.c3, self.c4 = make_caregiver(), make_caregiver(), make_caregiver(), make_caregiver()
        link_doctor(self.p, self.d)
        link_caregiver(self.p, self.c1)
        link_caregiver(self.p, self.c2)
        link_caregiver(self.p, self.c3, status="pending")
        link_caregiver(self.p, self.c4, status="rejected")
        start = timezone.now() + timedelta(days=2)
        self.appt = Appointment.objects.create(
            patient=self.p, doctor=self.d, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30)
        )

    def recipients(self):
        return set(EmailNotification.objects.values_list("recipient_id", flat=True))

    def ids(self, *users):
        return {u.pk for u in users}

    def test_booked_by_patient(self):
        notify.visit_booked(self.appt, self.p)
        self.assertEqual(self.recipients(), self.ids(self.d, self.c1, self.c2))
        rows = EmailNotification.objects
        self.assertEqual(rows.get(recipient=self.d).link_path, "dashboard/appointments")
        self.assertEqual(rows.get(recipient=self.c1).link_path, "dashboard/care-circle")
        self.assertEqual(set(rows.values_list("event_key", "title_key")), {(f"appt:{self.appt.pk}:booked", "visit_booked")})

    def test_booked_by_caregiver_skips_that_caregiver(self):
        notify.visit_booked(self.appt, self.c1)
        self.assertEqual(self.recipients(), self.ids(self.p, self.d, self.c2))
        self.assertEqual(EmailNotification.objects.get(recipient=self.p).link_path, "dashboard/care-circle")

    def test_cancelled_by_doctor(self):
        notify.visit_cancelled(self.appt, self.d)
        self.assertEqual(self.recipients(), self.ids(self.p, self.c1, self.c2))
        self.assertEqual(
            set(EmailNotification.objects.values_list("event_key", "title_key")),
            {(f"appt:{self.appt.pk}:cancelled", "visit_cancelled")},
        )

    def test_pending_and_rejected_caregivers_get_nothing(self):
        notify.visit_cancelled(self.appt, self.p)
        self.assertFalse(self.recipients() & self.ids(self.c3, self.c4))

    def test_visit_without_doctor_still_notifies_others(self):
        self.appt.doctor = None
        self.appt.save()
        notify.visit_booked(self.appt, self.p)
        self.assertEqual(self.recipients(), self.ids(self.c1, self.c2))

    def test_update_posted(self):
        u = FamilyUpdate.objects.create(patient=self.p, caregiver=self.c1, summary="Pharmacy run")
        notify.update_posted(u)
        self.assertEqual(self.recipients(), self.ids(self.p, self.c2))
        self.assertEqual(
            set(EmailNotification.objects.values_list("event_key", "title_key")), {(f"update:{u.pk}", "family_update")}
        )

    def test_agent_update_sends_nothing(self):
        u = FamilyUpdate.objects.create(patient=self.p, summary="Agent note", source=FamilyUpdate.Source.AGENT)
        self.assertEqual(notify.update_posted(u), 0)
        self.assertFalse(EmailNotification.objects.exists())

    def test_user_listed_twice_gets_one_row(self):
        self.appt.caregiver = self.c1
        self.appt.save()
        self.assertEqual(notify.visit_booked(self.appt, self.p), 3)
        self.assertEqual(EmailNotification.objects.filter(recipient=self.c1).count(), 1)
