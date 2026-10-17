"""Characterization tests: doctor slots, slot booking, cancellation, and the updates/appointments feeds."""
from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from carecircle.models import Appointment, AppointmentSlot, FamilyUpdate

from .helpers import CareCircleTestCase


class SlotTests(CareCircleTestCase):
    def setUp(self):
        super().setUp()
        self.start = (timezone.now() + timedelta(days=2)).replace(microsecond=0)

    def _slot(self, offset_min=0, length_min=30):
        s = self.start + timedelta(minutes=offset_min)
        return {"starts_at": s.isoformat(), "ends_at": (s + timedelta(minutes=length_min)).isoformat()}

    def test_doctor_only(self):
        r = self.get(self.patient, "my-appointment-slots")
        self.assertEqual((r.status_code, r.data["detail"]), (403, "Only doctors can perform this action."))
        self.assertEqual(self.post(self.caregiver, "my-appointment-slots/bulk", {"slots": []}).status_code, 403)
        self.assertEqual(self.delete(self.patient, "my-appointment-slots/1").status_code, 403)

    def test_create_list_overlap(self):
        r = self.post(self.doctor, "my-appointment-slots", self._slot())
        self.assertEqual(r.status_code, 201)
        self.assertFalse(r.data["is_booked"])
        self.assertEqual(self.post(self.doctor, "my-appointment-slots", self._slot(15)).status_code, 409)
        listing = self.get(self.doctor, "my-appointment-slots").data
        self.assertEqual(listing["total"], 1)

    def test_create_validation(self):
        self.assertEqual(self.post(self.doctor, "my-appointment-slots", {"ends_at": self._slot()["ends_at"]}).status_code, 400)
        self.assertEqual(self.post(self.doctor, "my-appointment-slots", {"starts_at": "nope", "ends_at": "nope"}).status_code, 400)
        backwards = {"starts_at": self._slot()["ends_at"], "ends_at": self._slot()["starts_at"]}
        self.assertEqual(self.post(self.doctor, "my-appointment-slots", backwards).status_code, 400)

    def test_bulk_skips_overlaps(self):
        self.post(self.doctor, "my-appointment-slots", self._slot())
        r = self.post(self.doctor, "my-appointment-slots/bulk", {"slots": [self._slot(0), self._slot(30), self._slot(60)]})
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.data["created"], r.data["skipped"]), (2, 1))
        self.assertEqual(self.post(self.doctor, "my-appointment-slots/bulk", {"slots": "x"}).status_code, 400)
        self.assertEqual(self.post(self.doctor, "my-appointment-slots/bulk", {"slots": [1]}).status_code, 400)

    def test_book_slot_then_cancel_frees_it(self):
        slot_id = self.post(self.doctor, "my-appointment-slots", self._slot()).data["id"]
        bookable = self.get(self.patient, "bookable-slots", {"doctor_id": self.doctor.pk}).data
        self.assertEqual([s["id"] for s in bookable["items"]], [slot_id])

        r = self.post(self.patient, "book-appointment", {"slot_id": slot_id, "title": "  "})
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.data["title"], r.data["booking_slot_id"], r.data["status"]), ("Consultation", slot_id, "scheduled"))
        self.assertEqual(self.post(self.patient, "book-appointment", {"slot_id": slot_id}).status_code, 409)
        self.assertEqual(self.get(self.patient, "bookable-slots", {"doctor_id": self.doctor.pk}).data["total"], 0)
        self.assertEqual(self.delete(self.doctor, f"my-appointment-slots/{slot_id}").status_code, 409)

        appt_id = r.data["id"]
        self.assertEqual(self.post(self.other_patient, f"appointments/{appt_id}/cancel").status_code, 404)
        self.assertEqual(self.post(self.doctor, f"appointments/{appt_id}/cancel").status_code, 403)
        cancelled = self.post(self.caregiver, f"appointments/{appt_id}/cancel")
        self.assertEqual((cancelled.status_code, cancelled.data["status"], cancelled.data["booking_slot_id"]), (200, "cancelled", None))
        self.assertEqual(self.post(self.patient, f"appointments/{appt_id}/cancel").status_code, 400)
        self.assertEqual(self.delete(self.doctor, f"my-appointment-slots/{slot_id}").status_code, 204)

    def test_booking_rules(self):
        slot_id = self.post(self.doctor, "my-appointment-slots", self._slot()).data["id"]
        self.assertEqual(self.post(self.patient, "book-appointment", {}).status_code, 400)
        self.assertEqual(self.post(self.patient, "book-appointment", {"slot_id": "x"}).status_code, 400)
        self.assertEqual(self.post(self.patient, "book-appointment", {"slot_id": 999999}).status_code, 404)
        self.assertEqual(self.post(self.other_patient, "book-appointment", {"slot_id": slot_id}).status_code, 403)
        self.assertEqual(self.post(self.patient, "book-appointment", {"slot_id": slot_id, "patient_id": self.other_patient.pk}).status_code, 403)
        self.assertEqual(self.post(self.caregiver, "book-appointment", {"slot_id": slot_id}).status_code, 400)
        self.assertEqual(self.post(self.other_caregiver, "book-appointment", {"slot_id": slot_id, "patient_id": self.patient.pk}).status_code, 403)
        self.assertEqual(self.post(self.doctor, "book-appointment", {"slot_id": slot_id}).status_code, 403)
        r = self.post(self.caregiver, "book-appointment", {"slot_id": slot_id, "patient_id": self.patient.pk})
        self.assertEqual((r.status_code, r.data["patient_id"]), (201, self.patient.pk))

    def test_past_slot_is_not_bookable(self):
        past = AppointmentSlot.objects.create(
            doctor=self.doctor, starts_at=timezone.now() - timedelta(hours=2), ends_at=timezone.now() - timedelta(hours=1)
        )
        self.assertEqual(self.get(self.patient, "bookable-slots", {"doctor_id": self.doctor.pk}).data["total"], 0)
        self.assertEqual(self.post(self.patient, "book-appointment", {"slot_id": past.pk}).status_code, 409)

    def test_bookable_slots_validation(self):
        self.assertEqual(self.get(self.patient, "bookable-slots").status_code, 400)
        self.assertEqual(self.get(self.patient, "bookable-slots", {"doctor_id": "x"}).status_code, 400)
        self.assertEqual(self.get(self.other_patient, "bookable-slots", {"doctor_id": self.doctor.pk}).status_code, 403)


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

    def test_appointments_feed(self):
        r = self.get(self.patient, "appointments")
        self.assertEqual(r.data["total"], 1)
        self.assertEqual((r.data["items"][0]["doctor_name"], r.data["items"][0]["caregiver_name"]), ("Dana Doc", "Unknown"))
        self.assertEqual(self.get(self.other_caregiver, "appointments", {"patient_id": self.patient.pk}).status_code, 403)
        self.assertEqual(self.get(self.other_patient, "appointments").data["total"], 0)
