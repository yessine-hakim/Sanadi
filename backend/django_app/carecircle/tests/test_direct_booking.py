from __future__ import annotations

import threading
from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from carecircle.models import Appointment, DoctorAvailability
from users.models import DoctorProfile, PatientDoctorLink

User = get_user_model()
URL = "/api/v1/care-circle/book-direct"


class DirectBookingTests(TransactionTestCase):
    def setUp(self):
        self.doctor = User.objects.create_user(username="db-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        self.patients = []
        for name in ("db-pat1", "db-pat2"):
            patient = User.objects.create_user(username=name, password="x", role="patient")
            PatientDoctorLink.objects.create(patient=patient, doctor=self.doctor)
            self.patients.append(patient)
        for day in range(7):
            DoctorAvailability.objects.create(
                doctor=self.doctor, day_of_week=day, start_time=time(9), end_time=time(17), slot_duration_min=30
            )
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.starts_at = timezone.make_aware(datetime.combine(tomorrow, time(10))).isoformat()

    def _book(self, patient, title="Consultation"):
        client = APIClient()
        client.force_authenticate(patient)
        return client.post(URL, {"doctor_id": self.doctor.pk, "starts_at": self.starts_at, "title": title}, format="json")

    def test_two_patients_booking_the_same_time_concurrently_get_one_appointment(self):
        first_paused, release = threading.Event(), threading.Event()
        real_create = Appointment.objects.create
        statuses = []

        def create_pausing_first(**kwargs):
            # The first booking stops after its overlap check, so the second one runs inside that window.
            if not first_paused.is_set():
                first_paused.set()
                release.wait(5)
            return real_create(**kwargs)

        def book(patient):
            try:
                statuses.append(self._book(patient).status_code)
            finally:
                connection.close()

        with patch.object(Appointment.objects, "create", side_effect=create_pausing_first):
            a = threading.Thread(target=book, args=(self.patients[0],))
            a.start()
            self.assertTrue(first_paused.wait(5))
            b = threading.Thread(target=book, args=(self.patients[1],))
            b.start()
            b.join(1.5)  # with a lock, b waits here until a commits
            release.set()
            a.join(10)
            b.join(10)

        self.assertEqual(Appointment.objects.filter(doctor=self.doctor).count(), 1)
        self.assertEqual(sorted(statuses), [201, 409])

    def test_long_title_is_truncated_to_the_column_length(self):
        r = self._book(self.patients[0], title="x" * 300)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(Appointment.objects.get().title), 255)

    def test_unlink_between_the_outer_check_and_the_lock_rejects_the_booking(self):
        import carecircle.views.availability as availability
        real_slots = availability._compute_slots_for_date

        def slots_then_unlink(*args, **kwargs):
            # Runs after the outer link check and before the doctor-row lock.
            PatientDoctorLink.objects.filter(patient=self.patients[0], doctor=self.doctor).delete()
            return real_slots(*args, **kwargs)

        with patch.object(availability, "_compute_slots_for_date", side_effect=slots_then_unlink):
            r = self._book(self.patients[0])
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Appointment.objects.filter(doctor=self.doctor).exists())
