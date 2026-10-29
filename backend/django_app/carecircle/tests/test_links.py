"""Characterization tests: care-team discovery, doctor links and caregiver invitations."""
from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from carecircle.models import Appointment
from users.models import DoctorProfile, PatientCaregiverLink, PatientDoctorLink

from .helpers import CareCircleTestCase, User


class RoleGateTests(CareCircleTestCase):
    PATIENT_ONLY = ["available-doctors", "my-doctor", "my-caregiver"]

    def test_patient_only_endpoints_refuse_other_roles(self):
        for path in self.PATIENT_ONLY:
            for user in (self.doctor, self.caregiver):
                r = self.get(user, path)
                self.assertEqual(r.status_code, 403, path)
                self.assertEqual(r.data["detail"], "Only patients can perform this action.")

    def test_caregiver_only_endpoints_refuse_other_roles(self):
        r = self.get(self.patient, "pending-invitations")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.data["detail"], "Only caregivers can perform this action.")
        r = self.post(self.doctor, "pending-invitations/1/respond", {"action": "accept"})
        self.assertEqual(r.status_code, 403)

    def test_patient_only_delete_refuses_caregiver(self):
        link = PatientCaregiverLink.objects.get()
        self.assertEqual(self.delete(self.caregiver, f"my-caregiver/{link.pk}").status_code, 403)
        self.assertTrue(PatientCaregiverLink.objects.exists())

    def test_unauthenticated_is_rejected(self):
        self.assertIn(self.get(None, "my-doctor").status_code, (401, 403))


class DoctorLinkTests(CareCircleTestCase):
    def test_list_my_doctors(self):
        r = self.get(self.patient, "my-doctor")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["total"], 1)
        row = r.data["items"][0]
        self.assertEqual((row["doctor_id"], row["name"], row["specialization"]), (self.doctor.pk, "Dana Doc", "Endocrinology"))

    def test_available_doctors_excludes_linked(self):
        self.assertEqual(self.get(self.patient, "available-doctors").data["total"], 0)
        self.assertEqual(self.get(self.other_patient, "available-doctors").data["total"], 1)

    def test_available_doctors_hide_license_number(self):
        row = self.get(self.other_patient, "available-doctors").data["items"][0]
        self.assertNotIn("license_number", row)

    def test_link_then_duplicate_then_unlink(self):
        r = self.post(self.other_patient, "my-doctor", {"doctor_id": self.doctor.pk})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["doctor_id"], self.doctor.pk)
        self.assertEqual(self.post(self.other_patient, "my-doctor", {"doctor_id": self.doctor.pk}).status_code, 409)
        link_id = r.data["id"]
        self.assertEqual(self.delete(self.patient, f"my-doctor/{link_id}").status_code, 404)
        self.assertEqual(self.delete(self.other_patient, f"my-doctor/{link_id}").status_code, 204)
        self.assertFalse(PatientDoctorLink.objects.filter(pk=link_id).exists())

    def test_unlink_doctor_cancels_only_future_scheduled(self):
        other_doc = User.objects.create_user(username="cc-doc2", password="x", role="doctor")
        DoctorProfile.objects.create(user=other_doc, is_verified=True)
        PatientDoctorLink.objects.create(patient=self.patient, doctor=other_doc)
        now = timezone.now()

        def visit(doctor, days, status="scheduled"):
            start = now + timedelta(days=days)
            return Appointment.objects.create(patient=self.patient, doctor=doctor, title="V", starts_at=start, ends_at=start + timedelta(minutes=30), status=status)

        past, future, done, other = visit(self.doctor, -1), visit(self.doctor, 1), visit(self.doctor, 2, "completed"), visit(other_doc, 1)
        link = PatientDoctorLink.objects.get(patient=self.patient, doctor=self.doctor)
        self.assertEqual(self.delete(self.patient, f"my-doctor/{link.pk}").status_code, 204)
        for appt in (past, future, done, other):
            appt.refresh_from_db()
        self.assertEqual((past.status, done.status, other.status), ("scheduled", "completed", "scheduled"))
        self.assertEqual((future.status, future.cancelled_by, future.cancelled_at is not None), ("cancelled", self.patient, True))

    def test_link_requires_doctor_id(self):
        self.assertEqual(self.post(self.patient, "my-doctor", {}).status_code, 400)

    def test_booking_doctors_for_patient_and_caregiver(self):
        self.assertEqual(self.get(self.patient, "booking/doctors").data["total"], 1)
        self.assertEqual(self.get(self.patient, "booking/doctors", {"patient_id": self.other_patient.pk}).status_code, 403)
        self.assertEqual(self.get(self.caregiver, "booking/doctors").status_code, 400)
        self.assertEqual(self.get(self.caregiver, "booking/doctors", {"patient_id": self.patient.pk}).data["total"], 1)
        self.assertEqual(self.get(self.other_caregiver, "booking/doctors", {"patient_id": self.patient.pk}).status_code, 403)
        self.assertEqual(self.get(self.doctor, "booking/doctors").status_code, 403)


class InvitationTests(CareCircleTestCase):
    def _invite(self, patient=None, caregiver=None):
        return self.post(patient or self.other_patient, "my-caregiver", {"identifier": (caregiver or self.other_caregiver).username})

    def test_invite_lists_as_pending_for_both_sides(self):
        r = self._invite()
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.data["status"], r.data["responded_at"]), ("pending", None))
        self.assertEqual(self._invite().status_code, 409)

        mine = self.get(self.other_patient, "my-caregiver").data
        self.assertEqual([i["status"] for i in mine["items"]], ["pending"])
        inbox = self.get(self.other_caregiver, "pending-invitations").data
        self.assertEqual([i["patient_id"] for i in inbox["items"]], [self.other_patient.pk])
        # Accepted links are not in the inbox.
        self.assertEqual(self.get(self.caregiver, "pending-invitations").data["total"], 0)

    def test_invite_validation(self):
        self.assertEqual(self.post(self.patient, "my-caregiver", {}).status_code, 400)
        self.assertEqual(self.post(self.patient, "my-caregiver", {"identifier": "  "}).status_code, 400)

    def test_invite_identifier_is_trimmed_and_case_insensitive(self):
        self.other_caregiver.email = "Care2@Example.com"
        self.other_caregiver.save()
        for ident in ("  CC-CARE2 ", "CARE2@EXAMPLE.COM"):
            r = self.post(self.other_patient, "my-caregiver", {"identifier": ident})
            self.assertEqual(r.status_code, 201, ident)
            self.assertEqual(r.data["caregiver_id"], self.other_caregiver.pk)
            PatientCaregiverLink.objects.filter(patient=self.other_patient).delete()

    def test_invite_ambiguous_email_matches_nobody(self):
        for name in ("dup1", "dup2"):
            User.objects.create_user(username=name, password="x", role="caregiver", email="shared@example.com")
        miss = "No caregiver found with that username or email."
        for ident in ("shared@example.com", self.other_patient.username, self.doctor.username):
            r = self.post(self.patient, "my-caregiver", {"identifier": ident})
            self.assertEqual((r.status_code, r.data["detail"]), (404, miss), ident)

    def test_reinvite_after_rejection(self):
        link_id = self._invite().data["id"]
        self.post(self.other_caregiver, f"pending-invitations/{link_id}/respond", {"action": "reject"})
        r = self._invite()
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["id"], r.data["status"], r.data["responded_at"]), (link_id, "pending", None))
        self.assertIsNone(PatientCaregiverLink.objects.get(pk=link_id).responded_at)
        self.assertEqual(self._invite().status_code, 409)

    def test_available_caregivers_route_is_gone(self):
        self.assertEqual(self.get(self.patient, "available-caregivers").status_code, 404)

    def test_caregiver_leaves(self):
        path = f"my-patients/{self.patient.pk}"
        self.assertEqual(self.delete(self.patient, path).status_code, 403)
        self.assertEqual(self.delete(self.other_caregiver, path).status_code, 404)
        self.assertEqual(self.delete(self.caregiver, path).status_code, 204)
        self.assertFalse(PatientCaregiverLink.objects.filter(patient=self.patient, caregiver=self.caregiver).exists())
        self.assertEqual(self.delete(self.caregiver, path).status_code, 404)

    def test_accept(self):
        link_id = self._invite().data["id"]
        r = self.post(self.other_caregiver, f"pending-invitations/{link_id}/respond", {"action": " Accept "})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["status"], "accepted")
        self.assertIsNotNone(PatientCaregiverLink.objects.get(pk=link_id).responded_at)
        # Already answered: no longer pending.
        self.assertEqual(self.post(self.other_caregiver, f"pending-invitations/{link_id}/respond", {"action": "reject"}).status_code, 404)

    def test_decline(self):
        link_id = self._invite().data["id"]
        r = self.post(self.other_caregiver, f"pending-invitations/{link_id}/respond", {"action": "reject"})
        self.assertEqual(r.data["status"], "rejected")
        self.assertEqual(self.get(self.other_patient, "my-caregiver").data["items"][0]["status"], "rejected")

    def test_respond_validation(self):
        link_id = self._invite().data["id"]
        self.assertEqual(self.post(self.other_caregiver, f"pending-invitations/{link_id}/respond", {"action": "maybe"}).status_code, 400)
        self.assertEqual(self.post(self.caregiver, f"pending-invitations/{link_id}/respond", {"action": "accept"}).status_code, 404)
        self.assertEqual(PatientCaregiverLink.objects.get(pk=link_id).status, "pending")

    def test_patient_removes_caregiver_link(self):
        link = PatientCaregiverLink.objects.get(patient=self.patient)
        self.assertEqual(self.delete(self.other_patient, f"my-caregiver/{link.pk}").status_code, 404)
        self.assertEqual(self.delete(self.patient, f"my-caregiver/{link.pk}").status_code, 204)
        self.assertFalse(User.objects.get(pk=self.patient.pk).caregiver_links.exists())
