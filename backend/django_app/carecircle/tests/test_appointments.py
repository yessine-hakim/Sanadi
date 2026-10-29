"""Characterization tests: removed slot routes, cancellation, and the updates/appointments feeds."""
from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from carecircle.models import Appointment, FamilyUpdate

from .helpers import CareCircleTestCase


class RemovedRoutesTests(CareCircleTestCase):
    def test_slot_routes_are_gone(self):
        for path in ("my-appointment-slots", "bookable-slots", "book-appointment"):
            self.assertEqual(self.get(self.doctor, path).status_code, 404)

    def test_cancel_scheduled_visit(self):
        start = timezone.now() + timedelta(days=1)
        appt = Appointment.objects.create(patient=self.patient, doctor=self.doctor, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30))
        r = self.post(self.patient, f"appointments/{appt.pk}/cancel")
        self.assertEqual((r.status_code, r.data["status"]), (200, "cancelled"))
        self.assertNotIn("booking_slot_id", r.data)

    def test_cancel_records_who_and_when(self):
        start = timezone.now() + timedelta(days=1)
        appt = Appointment.objects.create(patient=self.patient, doctor=self.doctor, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30))
        item = self.get(self.patient, "appointments")
        self.assertEqual(item.data["items"][0]["cancelled_by_name"], None)
        self.assertEqual(item.data["items"][0]["cancelled_at"], None)
        r = self.post(self.caregiver, f"appointments/{appt.pk}/cancel")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["cancelled_by_name"], self.caregiver.username)
        self.assertIsNotNone(r.data["cancelled_at"])

    def test_cancel_permissions(self):
        start = timezone.now() + timedelta(days=1)
        appt = Appointment.objects.create(patient=self.patient, doctor=self.doctor, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30))
        path = f"appointments/{appt.pk}/cancel"
        self.assertEqual(self.post(self.other_patient, path).status_code, 404)
        self.assertEqual(self.post(self.doctor, path).status_code, 403)
        self.assertEqual(self.post(self.caregiver, path).status_code, 200)
        self.assertEqual(self.post(self.patient, path).status_code, 400)


class FeedTests(CareCircleTestCase):
    def setUp(self):
        super().setUp()
        FamilyUpdate.objects.create(patient=self.patient, caregiver=self.caregiver, summary="human note")
        FamilyUpdate.objects.create(patient=self.patient, source=FamilyUpdate.Source.AGENT, summary="for patient")
        FamilyUpdate.objects.create(
            patient=self.patient, caregiver=self.caregiver, source=FamilyUpdate.Source.AGENT, summary="for caregiver"
        )
        start = timezone.now() + timedelta(days=1)
        Appointment.objects.create(patient=self.patient, doctor=self.doctor, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30))

    def test_doctors_are_refused(self):
        for path in ("updates", "appointments"):
            r = self.get(self.doctor, path)
            self.assertEqual((r.status_code, r.data["detail"]), (403, "Care Circle is only available to patients and caregivers."))

    def test_agent_updates_are_filtered_per_viewer(self):
        mine = {u["summary"] for u in self.get(self.patient, "updates").data["items"]}
        self.assertEqual(mine, {"human note", "for patient"})
        theirs = {u["summary"] for u in self.get(self.caregiver, "updates", {"patient_id": self.patient.pk}).data["items"]}
        self.assertEqual(theirs, {"human note", "for caregiver"})
        agent = next(u for u in self.get(self.patient, "updates").data["items"] if u["source"] == "agent")
        self.assertEqual(agent["from_name"], "Care agent")

    def test_caregiver_posts_note(self):
        r = self.post(self.caregiver, "updates", {"patient_id": self.patient.pk, "summary": "  Walked 30 minutes  "})
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.data["source"], r.data["from_name"], r.data["summary"]), ("human", self.caregiver.username, "Walked 30 minutes"))
        self.assertEqual(r.data["patient_id"], self.patient.pk)
        self.assertIn("Walked 30 minutes", {u["summary"] for u in self.get(self.patient, "updates").data["items"]})

    def test_post_update_validation(self):
        pid = self.patient.pk
        for body in ({"patient_id": pid, "summary": "   "}, {"patient_id": pid, "summary": "x" * 1001}, {"summary": "hello"}):
            self.assertEqual(self.post(self.caregiver, "updates", body).status_code, 400)
        self.assertEqual(self.post(self.caregiver, "updates", {"patient_id": pid, "summary": "x" * 1000}).status_code, 201)

    def test_post_update_permissions(self):
        body = {"patient_id": self.patient.pk, "summary": "hello"}
        self.assertEqual(self.post(self.patient, "updates", body).status_code, 403)
        self.assertEqual(self.post(self.doctor, "updates", body).status_code, 403)
        self.assertEqual(self.post(self.other_caregiver, "updates", body).status_code, 403)

    def test_appointments_feed(self):
        r = self.get(self.patient, "appointments")
        self.assertEqual(r.data["total"], 1)
        self.assertEqual((r.data["items"][0]["doctor_name"], r.data["items"][0]["caregiver_name"]), ("Dana Doc", "Unknown"))
        self.assertEqual(self.get(self.other_caregiver, "appointments", {"patient_id": self.patient.pk}).status_code, 403)
        self.assertEqual(self.get(self.other_patient, "appointments").data["total"], 0)
