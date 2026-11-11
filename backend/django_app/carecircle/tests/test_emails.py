"""Care circle actions queue title-only emails for everyone involved except the actor."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.utils import timezone

from carecircle.models import Appointment, DoctorAvailability
from notifications.models import EmailNotification
from notifications.tasks import send_pending
from users.models import DoctorProfile, PatientDoctorLink

from .helpers import CareCircleTestCase

User = get_user_model()


class CareCircleEmailTests(CareCircleTestCase):
    def setUp(self):
        super().setUp()
        for user in (self.doctor, self.patient, self.caregiver, self.other_patient, self.other_caregiver):
            user.email = f"{user.username}@example.com"
            user.save(update_fields=["email"])
        for day in range(7):
            DoctorAvailability.objects.create(
                doctor=self.doctor, day_of_week=day, start_time=time(9), end_time=time(17), slot_duration_min=30
            )
        self.slot = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time(10)))
        self.enqueues = {}
        for module in ("availability", "appointments", "doctor", "updates", "team"):
            patcher = mock.patch(f"carecircle.views.{module}.enqueue_after_commit")
            self.enqueues[module] = patcher.start()
            self.addCleanup(patcher.stop)

    def recipients(self):
        return set(EmailNotification.objects.values_list("recipient_id", flat=True))

    def visit(self, start=None):
        start = start or timezone.now() + timedelta(days=2)
        return Appointment.objects.create(
            patient=self.patient, doctor=self.doctor, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30)
        )

    def book(self, user, doctor=None):
        body = {"doctor_id": (doctor or self.doctor).pk, "starts_at": self.slot.isoformat(), "title": "Consultation"}
        return self.post(user, "book-direct", body)

    def doctor_patch(self, appt, outcome):
        return self.as_user(self.doctor).patch(
            f"/api/v1/care-circle/doctor-appointments/{appt.pk}", {"status": outcome}, format="json"
        )

    def test_patient_booking_emails_doctor_and_caregiver(self):
        r = self.book(self.patient)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.recipients(), {self.doctor.pk, self.caregiver.pk})
        self.assertEqual(
            set(EmailNotification.objects.values_list("event_key", flat=True)), {f"appt:{r.json()['id']}:booked"}
        )
        self.enqueues["availability"].assert_called_once_with(send_pending)

    def test_refused_booking_writes_no_rows(self):
        self.visit(start=self.slot)
        self.assertEqual(self.book(self.patient).status_code, 409)
        rival = User.objects.create_user(username="cc-doc3", password="x", role="doctor")
        DoctorProfile.objects.create(user=rival, is_verified=True)
        DoctorAvailability.objects.create(doctor=rival, day_of_week=self.slot.weekday(), start_time=time(9), end_time=time(17))
        self.assertEqual(self.book(self.patient, doctor=rival).status_code, 403)
        self.assertFalse(EmailNotification.objects.exists())
        self.enqueues["availability"].assert_not_called()

    def test_patient_cancel_emails_doctor_and_caregiver(self):
        appt = self.visit()
        self.assertEqual(self.post(self.patient, f"appointments/{appt.pk}/cancel").status_code, 200)
        self.assertEqual(self.recipients(), {self.doctor.pk, self.caregiver.pk})
        self.assertEqual(
            set(EmailNotification.objects.values_list("event_key", "title_key")),
            {(f"appt:{appt.pk}:cancelled", "visit_cancelled")},
        )
        self.enqueues["appointments"].assert_called_once_with(send_pending)

    def test_cancel_of_cancelled_or_others_appointment_writes_no_rows(self):
        appt = self.visit()
        appt.status = Appointment.Status.CANCELLED
        appt.save()
        self.assertEqual(self.post(self.patient, f"appointments/{appt.pk}/cancel").status_code, 400)
        self.assertEqual(self.post(self.other_patient, f"appointments/{self.visit().pk}/cancel").status_code, 404)
        self.assertFalse(EmailNotification.objects.exists())
        self.enqueues["appointments"].assert_not_called()

    def test_doctor_cancel_emails_patient_and_caregiver(self):
        appt = self.visit()
        self.assertEqual(self.doctor_patch(appt, "cancelled").status_code, 200)
        self.assertEqual(self.recipients(), {self.patient.pk, self.caregiver.pk})
        self.enqueues["doctor"].assert_called_once_with(send_pending)

    def test_doctor_completed_or_no_show_writes_no_rows(self):
        for outcome in ("completed", "no_show"):
            appt = self.visit(start=timezone.now() - timedelta(hours=1))
            self.assertEqual(self.doctor_patch(appt, outcome).status_code, 200)
        self.assertEqual(self.doctor_patch(self.visit(), "completed").status_code, 409)
        self.assertFalse(EmailNotification.objects.exists())
        self.enqueues["doctor"].assert_not_called()

    def test_caregiver_update_emails_patient(self):
        r = self.post(self.caregiver, "updates", {"patient_id": self.patient.pk, "summary": "Pharmacy run"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.recipients(), {self.patient.pk})
        self.assertEqual(EmailNotification.objects.get().title_key, "family_update")
        self.enqueues["updates"].assert_called_once_with(send_pending)

    def test_refused_update_writes_no_rows(self):
        r = self.post(self.other_caregiver, "updates", {"patient_id": self.patient.pk, "summary": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(EmailNotification.objects.exists())
        self.enqueues["updates"].assert_not_called()

    def test_opted_out_doctor_gets_no_visit_email(self):
        self.doctor.email_notifications = False
        self.doctor.save(update_fields=["email_notifications"])
        self.assertEqual(self.book(self.patient).status_code, 201)
        self.assertEqual(self.recipients(), {self.caregiver.pk})

    def test_removing_a_doctor_emails_about_each_cancelled_visit(self):
        future = self.visit()
        self.visit(start=timezone.now() - timedelta(days=1))  # a past visit is left alone
        link = PatientDoctorLink.objects.get(patient=self.patient, doctor=self.doctor)
        r = self.as_user(self.patient).delete(f"/api/v1/care-circle/my-doctor/{link.pk}")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.recipients(), {self.doctor.pk, self.caregiver.pk})
        self.assertEqual(
            set(EmailNotification.objects.values_list("event_key", flat=True)), {f"appt:{future.pk}:cancelled"}
        )
        self.enqueues["team"].assert_called_once_with(send_pending)
