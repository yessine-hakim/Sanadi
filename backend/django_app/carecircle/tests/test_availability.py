"""Characterization tests: weekly availability, computed open times, and direct booking."""
from __future__ import annotations

from datetime import datetime, time, timedelta

from django.utils import timezone

from carecircle.models import Appointment, DoctorAvailability

from .helpers import CareCircleTestCase

SCHEDULE = {
    "schedule": [{"day_of_week": d, "start_time": "09:00", "end_time": "12:00"} for d in range(7)],
    "slot_duration_min": 60,
    "lunch_start": "10:00",
    "lunch_end": "11:00",
}


class AvailabilityTests(CareCircleTestCase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + timedelta(days=1)

    def _at(self, hour, minute=0):
        return timezone.make_aware(datetime.combine(self.day, time(hour, minute))).isoformat()

    def test_doctor_only(self):
        r = self.get(self.patient, "my-availability")
        self.assertEqual((r.status_code, r.data["detail"]), (403, "Only doctors can perform this action."))
        self.assertEqual(self.post(self.caregiver, "my-availability", SCHEDULE).status_code, 403)

    def test_replace_schedule(self):
        r = self.post(self.doctor, "my-availability", SCHEDULE)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data["items"]), 7)
        self.assertEqual(r.data["items"][0]["lunch_start"], "10:00")
        # Days left out are deleted.
        r = self.post(self.doctor, "my-availability", {**SCHEDULE, "schedule": SCHEDULE["schedule"][:2]})
        self.assertEqual([a["day_of_week"] for a in r.data["items"]], [0, 1])
        self.assertEqual(len(self.get(self.doctor, "my-availability").data["items"]), 2)

    def test_schedule_validation(self):
        bad = [
            {"schedule": "x"},
            {**SCHEDULE, "slot_duration_min": 2},
            {**SCHEDULE, "lunch_end": None},
            {**SCHEDULE, "lunch_start": "11:00", "lunch_end": "10:00"},
            {"schedule": [{"day_of_week": 7, "start_time": "09:00", "end_time": "10:00"}]},
            {"schedule": [{"day_of_week": 1, "start_time": "09:00", "end_time": "10:00"}] * 2},
            {"schedule": [{"day_of_week": 1, "start_time": "9am", "end_time": "10:00"}]},
            {"schedule": [{"day_of_week": 1, "start_time": "10:00", "end_time": "09:00"}]},
            {"schedule": ["x"]},
        ]
        for body in bad:
            self.assertEqual(self.post(self.doctor, "my-availability", body).status_code, 400, body)
        self.assertFalse(DoctorAvailability.objects.exists())

    def test_public_schedule_for_linked_patient_and_caregiver(self):
        self.post(self.doctor, "my-availability", SCHEDULE)
        params = {"doctor_id": self.doctor.pk}
        self.assertEqual(len(self.get(self.patient, "doctor-availability", params).data["items"]), 7)
        self.assertEqual(self.get(self.other_patient, "doctor-availability", params).status_code, 403)
        self.assertEqual(self.get(self.caregiver, "doctor-availability", params).status_code, 400)
        self.assertEqual(len(self.get(self.caregiver, "doctor-availability", {**params, "patient_id": self.patient.pk}).data["items"]), 7)
        self.assertEqual(self.get(self.doctor, "doctor-availability", params).status_code, 403)
        self.assertEqual(self.get(self.patient, "doctor-availability").status_code, 400)

    def test_available_times_skip_lunch_and_bookings(self):
        self.post(self.doctor, "my-availability", SCHEDULE)
        params = {"doctor_id": self.doctor.pk, "date": self.day.isoformat()}
        r = self.get(self.patient, "available-times", params)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([s["starts_at"] for s in r.data["items"]], [self._at(9), self._at(11)])

        booked = self.post(self.patient, "book-direct", {"doctor_id": self.doctor.pk, "starts_at": self._at(11)})
        self.assertEqual(booked.status_code, 201)
        self.assertEqual(datetime.fromisoformat(booked.data["ends_at"]), datetime.fromisoformat(self._at(12)))
        self.assertEqual([s["starts_at"] for s in self.get(self.patient, "available-times", params).data["items"]], [self._at(9)])

    def test_available_times_validation(self):
        self.assertEqual(self.get(self.patient, "available-times", {"date": "2030-01-01"}).status_code, 400)
        self.assertEqual(self.get(self.patient, "available-times", {"doctor_id": self.doctor.pk}).status_code, 400)
        self.assertEqual(self.get(self.patient, "available-times", {"doctor_id": self.doctor.pk, "date": "nope"}).status_code, 400)
        self.assertEqual(
            self.get(self.other_patient, "available-times", {"doctor_id": self.doctor.pk, "date": self.day.isoformat()}).status_code, 403
        )
        r = self.get(self.patient, "available-times", {"doctor_id": self.doctor.pk, "date": self.day.isoformat()})
        self.assertEqual(r.data, {"items": [], "date": self.day.isoformat()})

    def test_direct_booking_rules(self):
        self.post(self.doctor, "my-availability", SCHEDULE)
        body = {"doctor_id": self.doctor.pk}
        self.assertEqual(self.post(self.patient, "book-direct", {"starts_at": self._at(9)}).status_code, 400)
        self.assertEqual(self.post(self.patient, "book-direct", body).status_code, 400)
        self.assertEqual(self.post(self.patient, "book-direct", {**body, "starts_at": self._at(10)}).status_code, 409)
        self.assertEqual(self.post(self.patient, "book-direct", {**body, "starts_at": self._at(9, 30)}).status_code, 409)
        self.assertEqual(self.post(self.other_patient, "book-direct", {**body, "starts_at": self._at(9)}).status_code, 403)
        past = timezone.make_aware(datetime.combine(timezone.localdate() - timedelta(days=1), time(9))).isoformat()
        self.assertEqual(self.post(self.patient, "book-direct", {**body, "starts_at": past}).status_code, 409)

        r = self.post(self.caregiver, "book-direct", {**body, "starts_at": self._at(9), "patient_id": self.patient.pk})
        self.assertEqual(r.status_code, 201)
        appt = Appointment.objects.get(pk=r.data["id"])
        self.assertEqual((appt.patient_id, appt.caregiver_id, appt.title), (self.patient.pk, self.caregiver.pk, "Consultation"))
        self.assertEqual(self.post(self.patient, "book-direct", {**body, "starts_at": self._at(9)}).status_code, 409)

    def test_direct_booking_without_availability(self):
        r = self.post(self.patient, "book-direct", {"doctor_id": self.doctor.pk, "starts_at": self._at(9)})
        self.assertEqual((r.status_code, r.data["detail"]), (409, "Doctor has no availability on this day."))
