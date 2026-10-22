from __future__ import annotations

from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from audit.models import AuditEvent
from audit.recording import request_context
from clinical import cases
from clinical.models import CrisisEscalation
from clinical.views_cases import ClinicalCaseDetailView, ClinicalCaseListView
from coordination.models import CoordinationRun
from coordination.tests.factories import link_caregiver, link_doctor, make_caregiver, make_doctor, make_patient
from monitoring.models import HealthAlert
from psychology.models import PsychologyCrisisEvent, PsychologyProfile
from users.models import DoctorProfile

PAYLOAD_KEYS = {"id", "patient_id", "patient_name", "kind", "status", "summary", "physician_name", "created_at"}


class CaseApiTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.doctor = make_doctor()
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        self.patient = make_patient()
        link_doctor(self.patient, self.doctor)
        self.event = PsychologyCrisisEvent.objects.create(patient=self.patient, probability=0.9, action_taken="x")
        self.run = CoordinationRun.objects.create(patient=self.patient, reason="event")
        self.alerts = [self._alert() for _ in range(2)]
        self.case = CrisisEscalation.objects.create(
            patient=self.patient, kind="crisis", summary="Crisis", crisis_event=self.event, run=self.run
        )
        self.profile = PsychologyProfile.objects.create(user=self.patient, physician_review_required=True)

    def _alert(self):
        return HealthAlert.objects.create(
            patient=self.patient, title="t", message="m", severity="critical", triggered_at=timezone.now(), run=self.run
        )

    def _list(self, user):
        request = self.factory.get("/api/v1/clinical/cases")
        force_authenticate(request, user=user)
        with request_context(request):  # the middleware's job in production
            return ClinicalCaseListView.as_view()(request)

    def _patch(self, user, pk, body):
        request = self.factory.patch(f"/api/v1/clinical/cases/{pk}", body, format="json")
        force_authenticate(request, user=user)
        with request_context(request):
            return ClinicalCaseDetailView.as_view()(request, pk=pk)

    def test_list_returns_open_and_in_review_for_scope(self):
        in_review = CrisisEscalation.objects.create(
            patient=self.patient, kind="review_requested", status="in_review", summary="r"
        )
        CrisisEscalation.objects.create(patient=self.patient, summary="c", status="closed")
        other = make_patient()
        link_doctor(other, make_doctor())
        CrisisEscalation.objects.create(patient=other, summary="o")
        response = self._list(self.doctor)
        self.assertEqual(response.status_code, 200)
        self.assertEqual({i["id"] for i in response.data["items"]}, {self.case.pk, in_review.pk})
        self.assertEqual(response.data["total"], 2)
        for item in response.data["items"]:
            self.assertEqual(set(item), PAYLOAD_KEYS)

    def test_list_records_scope_access(self):
        self._list(self.doctor)
        self.assertTrue(AuditEvent.objects.filter(patient_id=self.patient.pk, outcome="allowed").exists())

    def test_list_forbidden_for_patient_and_caregiver(self):
        caregiver = make_caregiver()
        link_caregiver(self.patient, caregiver)
        self.assertEqual(self._list(self.patient).status_code, 403)
        self.assertEqual(self._list(caregiver).status_code, 403)

    def test_unverified_doctor_sees_nothing_and_cannot_patch(self):
        doctor = make_doctor()
        link_doctor(self.patient, doctor)
        self.assertEqual(self._list(doctor).data["items"], [])
        self.assertEqual(self._patch(doctor, self.case.pk, {"status": "in_review"}).status_code, 403)

    def test_patch_forbidden_for_patient_and_caregiver(self):
        caregiver = make_caregiver()
        link_caregiver(self.patient, caregiver)
        for user in (self.patient, caregiver):
            self.assertEqual(self._patch(user, self.case.pk, {"status": "in_review"}).status_code, 403)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "open")

    def test_update_case_rejects_other_statuses(self):
        with self.assertRaises(cases.InvalidTransition):
            cases.update_case(self.case.pk, self.doctor, "open", "")

    def test_mark_in_review(self):
        response = self._patch(self.doctor, self.case.pk, {"status": "in_review"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "in_review")
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.physician_review_required)
        self.assertEqual(HealthAlert.objects.filter(status="active").count(), 2)

    def test_in_review_twice_is_400(self):
        self._patch(self.doctor, self.case.pk, {"status": "in_review"})
        self.assertEqual(self._patch(self.doctor, self.case.pk, {"status": "in_review"}).status_code, 400)

    def test_close_requires_note(self):
        for body in ({"status": "closed"}, {"status": "closed", "note": "   "}, {"status": "closed", "note": "x" * 2001}):
            self.assertEqual(self._patch(self.doctor, self.case.pk, body).status_code, 400)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "open")

    def test_close_side_effects(self):
        response = self._patch(self.doctor, self.case.pk, {"status": "closed", "note": " seen "})
        self.assertEqual(response.status_code, 200)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "closed")
        self.assertEqual(self.case.closed_by, self.doctor)
        self.assertIsNotNone(self.case.closed_at)
        self.assertEqual(self.case.resolution_note, "seen")
        self.event.refresh_from_db()
        self.assertIsNotNone(self.event.acknowledged_at)
        for alert in self.alerts:
            alert.refresh_from_db()
            self.assertEqual(alert.status, "resolved")
            self.assertIsNotNone(alert.resolved_at)
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.physician_review_required)

    def test_close_keeps_alerts_while_sibling_case_from_run_open(self):
        CrisisEscalation.objects.create(patient=self.patient, kind="review_requested", summary="s", run=self.run)
        self._patch(self.doctor, self.case.pk, {"status": "closed", "note": "ok"})
        self.assertEqual(HealthAlert.objects.filter(status="active").count(), 2)

    def test_close_keeps_lock_while_other_case_open(self):
        CrisisEscalation.objects.create(patient=self.patient, kind="review_requested", summary="s")
        self._patch(self.doctor, self.case.pk, {"status": "closed", "note": "ok"})
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.physician_review_required)

    def test_close_twice_is_409(self):
        self._patch(self.doctor, self.case.pk, {"status": "closed", "note": "ok"})
        self.assertEqual(self._patch(self.doctor, self.case.pk, {"status": "closed", "note": "ok"}).status_code, 409)

    def test_unknown_case_is_404(self):
        self.assertEqual(self._patch(self.doctor, self.case.pk + 999, {"status": "in_review"}).status_code, 404)

    def test_unlinked_doctor_is_403_and_audited(self):
        doctor = make_doctor()
        DoctorProfile.objects.create(user=doctor, is_verified=True)
        self.assertEqual(self._patch(doctor, self.case.pk, {"status": "closed"}).status_code, 403)
        self.assertTrue(AuditEvent.objects.filter(patient_id=self.patient.pk, outcome="denied").exists())

    def test_old_row_without_event_or_run_closes(self):
        old = CrisisEscalation.objects.create(patient=self.patient, summary="old")
        self.case.delete()
        response = self._patch(self.doctor, old.pk, {"status": "closed", "note": "ok"})
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.physician_review_required)

    def test_failure_while_unlocking_rolls_back(self):
        with mock.patch("clinical.cases.PsychologyProfile.objects.filter", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                cases.update_case(self.case.pk, self.doctor, "closed", "ok")
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "open")
        self.event.refresh_from_db()
        self.assertIsNone(self.event.acknowledged_at)
        self.assertEqual(HealthAlert.objects.filter(status="active").count(), 2)
