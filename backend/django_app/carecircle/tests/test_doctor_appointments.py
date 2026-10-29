"""Doctor appointment list and outcome endpoint."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.utils import timezone

from audit.models import AuditEvent
from carecircle.models import Appointment
from users.models import DoctorProfile

from .helpers import CareCircleTestCase

User = get_user_model()


class DoctorAppointmentTests(CareCircleTestCase):
    def _visit(self, offset: timedelta, **kw) -> Appointment:
        start = kw.pop("starts_at", None) or timezone.now() + offset
        kw.setdefault("doctor", self.doctor)
        return Appointment.objects.create(
            patient=self.patient, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30), **kw
        )

    def _patch(self, appt, status, user=None):
        return self.as_user(user or self.doctor).patch(
            f"/api/v1/care-circle/doctor-appointments/{appt.pk}", {"status": status}, format="json"
        )

    def test_list_is_doctor_only_and_own_visits(self):
        rival = User.objects.create_user(username="cc-doc2", password="x", role="doctor")
        DoctorProfile.objects.create(user=rival, is_verified=True, specialization="Endocrinology")
        self._visit(timedelta(days=-31))
        old = self._visit(timedelta(days=-29))
        soon = self._visit(timedelta(days=7))
        self._visit(timedelta(days=1), doctor=rival)
        for user in (self.patient, self.caregiver):
            self.assertEqual(self.get(user, "doctor-appointments").status_code, 403)
        r = self.get(self.doctor, "doctor-appointments")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([i["id"] for i in r.data["items"]], [old.pk, soon.pk])
        self.assertEqual(r.data["total"], 2)

    def test_list_is_capped_at_200_earliest(self):
        base = timezone.now() + timedelta(days=1)
        Appointment.objects.bulk_create(
            Appointment(
                patient=self.patient, doctor=self.doctor, title=f"V{i}",
                starts_at=base + timedelta(minutes=i), ends_at=base + timedelta(minutes=i + 1),
            )
            for i in range(201)
        )
        r = self.get(self.doctor, "doctor-appointments")
        self.assertEqual((len(r.data["items"]), r.data["total"]), (200, 200))
        self.assertEqual(r.data["items"][0]["title"], "V0")
        self.assertEqual(r.data["items"][-1]["title"], "V199")

    def test_list_records_scope_access(self):
        self._visit(timedelta(days=1))
        self._visit(timedelta(days=2))
        self.get(self.doctor, "doctor-appointments")
        events = AuditEvent.objects.filter(actor_id=self.doctor.pk, patient_id=self.patient.pk, outcome="allowed")
        self.assertEqual(events.count(), 1)

    def test_outcome_rules(self):
        future = self._visit(timedelta(days=1))
        r = self._patch(future, "completed")
        self.assertEqual((r.status_code, r.data["detail"]), (409, "The visit has not started yet."))
        r = self._patch(future, "cancelled")
        self.assertEqual((r.status_code, r.data["cancelled_by_name"]), (200, "Dana Doc"))
        self.assertEqual(r.data["status"], "cancelled")
        self.assertIsNotNone(r.data["cancelled_at"])

        now = timezone.now()
        edge = self._visit(timedelta(0), starts_at=now)
        with mock.patch("django.utils.timezone.now", return_value=now):
            r = self._patch(edge, "cancelled")
            self.assertEqual((r.status_code, r.data["detail"]), (409, "A visit that has started cannot be cancelled."))
            r = self._patch(edge, "no_show")
            self.assertEqual((r.status_code, r.data["status"]), (200, "no_show"))

    def test_second_outcome_is_409(self):
        appt = self._visit(timedelta(hours=-1))
        self.assertEqual(self._patch(appt, "completed").status_code, 200)
        r = self._patch(appt, "completed")
        self.assertEqual((r.status_code, r.data["detail"]), (409, "Only scheduled appointments can be changed."))

    def test_outcome_records_access(self):
        appt = self._visit(timedelta(hours=-1))
        self._patch(appt, "completed")
        events = AuditEvent.objects.filter(actor_id=self.doctor.pk, patient_id=self.patient.pk, outcome="allowed")
        self.assertEqual(events.count(), 1)

    def test_other_doctors_visit_is_404(self):
        rival = User.objects.create_user(username="cc-doc2", password="x", role="doctor")
        appt = self._visit(timedelta(hours=-1))
        self.assertEqual(self._patch(appt, "completed", user=rival).status_code, 404)
        self.assertEqual(self._patch(appt, "completed", user=self.patient).status_code, 403)

    def test_bad_status_is_400(self):
        appt = self._visit(timedelta(hours=-1))
        for bad in ("scheduled", "bogus"):
            self.assertEqual(self._patch(appt, bad).status_code, 400)
