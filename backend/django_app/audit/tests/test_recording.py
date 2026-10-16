from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from rest_framework.test import APIClient

from audit.middleware import AuditContextMiddleware
from audit.models import AuditEvent
from audit.recording import action_for, record_access, request_context
from documents.models import MedicalDocument
from nutrition.models import WeeklyWellnessPlan
from users.access import can_access_patient_documents, resolve_patient_scope
from users.models import DoctorProfile, PatientCaregiverLink, PatientDoctorLink

User = get_user_model()


def _request(method="get", name="documents-detail", path="/api/v1/documents/x"):
    request = getattr(RequestFactory(), method)(path)
    if name:
        request.resolver_match = SimpleNamespace(url_name=name)
    return request


class ActionForTests(TestCase):
    def test_mapping(self):
        cases = [
            ("GET", "documents-detail", "view"),
            ("HEAD", "documents-detail", "view"),
            ("POST", "documents-list-create", "change"),
            ("PUT", "documents-detail", "change"),
            ("PATCH", "documents-detail", "change"),
            ("DELETE", "documents-detail", "delete"),
            ("GET", "documents-download", "download"),
            ("POST", "documents-download", "download"),
            ("GET", "x_download", "download"),
            ("BREW", "documents-detail", "view"),
        ]
        for method, resource, expected in cases:
            with self.subTest(method=method, resource=resource):
                self.assertEqual(action_for(method, resource), expected)


class RecordingTestBase(TestCase):
    def setUp(self):
        self.patient = User.objects.create_user(username="a-pat", password="x", role="patient")
        self.other = User.objects.create_user(username="a-pat2", password="x", role="patient")
        self.doctor = User.objects.create_user(username="a-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self.caregiver = User.objects.create_user(username="a-care", password="x", role="caregiver")
        PatientCaregiverLink.objects.create(patient=self.patient, caregiver=self.caregiver, status="accepted")

    def rows(self):
        return list(AuditEvent.objects.order_by("id"))


class ChokepointTests(RecordingTestBase):
    def check(self, actor, patient_id):
        with request_context(_request()):
            return can_access_patient_documents(actor, patient_id)

    def test_linked_doctor_is_allowed_and_recorded(self):
        self.assertTrue(self.check(self.doctor, self.patient.pk))
        (row,) = self.rows()
        self.assertEqual(
            (row.actor_id, row.actor_role, row.patient_id, row.action, row.resource, row.outcome),
            (self.doctor.pk, "doctor", self.patient.pk, "view", "documents-detail", "allowed"),
        )

    def test_accepted_caregiver_is_recorded(self):
        self.assertTrue(self.check(self.caregiver, self.patient.pk))
        (row,) = self.rows()
        self.assertEqual((row.actor_role, row.outcome), ("caregiver", "allowed"))

    def test_patient_own_access_writes_nothing(self):
        self.assertTrue(self.check(self.patient, self.patient.pk))
        self.assertEqual(self.rows(), [])

    def test_patient_reaching_for_another_patient_is_denied_and_recorded(self):
        self.assertFalse(self.check(self.patient, self.other.pk))
        (row,) = self.rows()
        self.assertEqual((row.actor_id, row.patient_id, row.outcome), (self.patient.pk, self.other.pk, "denied"))

    def test_denials_are_recorded(self):
        unlinked = User.objects.create_user(username="u-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=unlinked, is_verified=True)
        unverified = User.objects.create_user(username="v-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=unverified, is_verified=False)
        PatientDoctorLink.objects.create(patient=self.patient, doctor=unverified)
        pending = User.objects.create_user(username="p-care", password="x", role="caregiver")
        PatientCaregiverLink.objects.create(patient=self.patient, caregiver=pending, status="pending")
        for actor in (unlinked, unverified, pending):
            with self.subTest(actor=actor.username):
                before = AuditEvent.objects.count()
                self.assertFalse(self.check(actor, self.patient.pk))
                self.assertEqual(AuditEvent.objects.count(), before + 1)
                self.assertEqual(AuditEvent.objects.order_by("-id").first().outcome, "denied")

    def test_no_request_context_writes_nothing(self):
        self.assertTrue(can_access_patient_documents(self.doctor, self.patient.pk))
        self.assertFalse(can_access_patient_documents(self.doctor, self.other.pk))
        self.assertEqual(self.rows(), [])

    def test_method_and_route_come_from_the_request(self):
        with request_context(_request("post", "documents-list-create")):
            can_access_patient_documents(self.doctor, self.patient.pk)
        with request_context(_request("get", "documents-download")):
            can_access_patient_documents(self.doctor, self.patient.pk)
        first, second = self.rows()
        self.assertEqual((first.action, first.resource), ("change", "documents-list-create"))
        self.assertEqual((second.action, second.resource), ("download", "documents-download"))

    def test_resource_falls_back_to_the_truncated_path(self):
        path = "/" + "p" * 100
        with request_context(_request(name=None, path=path)):
            can_access_patient_documents(self.doctor, self.patient.pk)
        (row,) = self.rows()
        self.assertEqual(row.resource, path[:64])


class ScopeTests(RecordingTestBase):
    def scope(self, user, raw):
        with request_context(_request()):
            return resolve_patient_scope(user, raw)

    def test_doctor_scope_records_one_row_per_patient(self):
        PatientDoctorLink.objects.create(patient=self.other, doctor=self.doctor)
        ids, error = self.scope(self.doctor, None)
        self.assertIsNone(error)
        self.assertEqual(sorted(ids), sorted([self.patient.pk, self.other.pk]))
        rows = self.rows()
        self.assertEqual(sorted(r.patient_id for r in rows), sorted(ids))
        self.assertEqual({(r.actor_id, r.outcome) for r in rows}, {(self.doctor.pk, "allowed")})

    def test_patient_scope_writes_nothing(self):
        self.scope(self.patient, None)
        self.assertEqual(self.rows(), [])

    def test_explicit_id_records_once_through_the_chokepoint(self):
        ids, error = self.scope(self.doctor, str(self.patient.pk))
        self.assertEqual((ids, error), ([self.patient.pk], None))
        self.assertEqual(len(self.rows()), 1)

    def test_caregiver_scope_records_accepted_links_only(self):
        PatientCaregiverLink.objects.create(patient=self.other, caregiver=self.caregiver, status="pending")
        ids, _ = self.scope(self.caregiver, None)
        self.assertEqual(ids, [self.patient.pk])
        (row,) = self.rows()
        self.assertEqual(row.patient_id, self.patient.pk)

    def test_scope_without_context_writes_nothing(self):
        resolve_patient_scope(self.doctor, None)
        self.assertEqual(self.rows(), [])

    def test_explicit_id_denial_is_recorded(self):
        ids, error = self.scope(self.doctor, str(self.other.pk))
        self.assertIsNone(ids)
        self.assertEqual(error.status_code, 403)
        (row,) = self.rows()
        self.assertEqual((row.actor_id, row.patient_id, row.outcome), (self.doctor.pk, self.other.pk, "denied"))

    def test_empty_doctor_scope_writes_nothing(self):
        lonely = User.objects.create_user(username="lonely-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=lonely, is_verified=True)
        self.assertEqual(self.scope(lonely, None), ([], None))
        self.assertEqual(self.rows(), [])


class FailOpenTests(RecordingTestBase):
    def test_a_raising_writer_does_not_change_the_answer(self):
        with (
            patch.object(AuditEvent.objects, "bulk_create", side_effect=RuntimeError("boom")),
            request_context(_request()),
            self.assertLogs("audit.recording", "ERROR"),
        ):
            self.assertTrue(can_access_patient_documents(self.doctor, self.patient.pk))
            self.assertFalse(can_access_patient_documents(self.doctor, self.other.pk))
            resolve_patient_scope(self.doctor, None)
        self.assertTrue(User.objects.filter(pk=self.patient.pk).exists())

    def test_a_real_database_error_rolls_back_only_the_savepoint(self):
        def bad_sql(rows):
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1/0")

        with (
            patch.object(AuditEvent.objects, "bulk_create", side_effect=bad_sql),
            request_context(_request()),
            self.assertLogs("audit.recording", "ERROR"),
        ):
            self.assertTrue(can_access_patient_documents(self.doctor, self.patient.pk))
        # the TestCase transaction is not poisoned
        self.assertTrue(User.objects.filter(pk=self.patient.pk).exists())
        self.assertEqual(self.rows(), [])

    def test_a_too_long_value_is_a_database_error_that_fails_open(self):
        actor = SimpleNamespace(pk=self.doctor.pk, role="doctor")
        real = AuditEvent.objects.bulk_create

        def overlong(rows):
            for row in rows:
                row.resource = "x" * 200  # bypass the truncation
            return real(rows)

        with (
            patch.object(AuditEvent.objects, "bulk_create", side_effect=overlong),
            request_context(_request()),
            self.assertLogs("audit.recording", "ERROR"),
        ):
            record_access(actor, self.patient.pk, "allowed")
        self.assertEqual(self.rows(), [])
        self.assertTrue(User.objects.filter(pk=self.patient.pk).exists())


class LogHygieneTests(RecordingTestBase):
    def test_a_failing_write_logs_the_error_type_not_its_message(self):
        with (
            patch.object(AuditEvent.objects, "bulk_create", side_effect=RuntimeError("Failing row contains (42, 7)")),
            request_context(_request()),
            self.assertLogs("audit.recording", "ERROR") as logs,
        ):
            record_access(self.doctor, self.patient.pk, "allowed")
        text = " ".join(logs.output)
        self.assertIn("RuntimeError", text)
        self.assertIn(str(self.doctor.pk), text)
        self.assertNotIn("Failing row", text)
        self.assertNotIn("Traceback", text)


class MiddlewareTests(RecordingTestBase):
    def test_context_is_set_for_the_view_and_reset_afterwards(self):
        def view(request):
            can_access_patient_documents(self.doctor, self.patient.pk)
            return HttpResponse("ok")

        AuditContextMiddleware(view)(_request())
        self.assertEqual(len(self.rows()), 1)
        can_access_patient_documents(self.doctor, self.patient.pk)
        self.assertEqual(len(self.rows()), 1)

    def test_a_real_endpoint_writes_one_row(self):
        doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="lab.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/lab.pdf",
            processing_status=MedicalDocument.ProcessingStatus.COMPLETED,
        )
        client = APIClient()
        client.force_authenticate(user=self.doctor)
        response = client.get(f"/api/v1/documents/{doc.pk}")
        self.assertEqual(response.status_code, 200)
        (row,) = self.rows()
        self.assertEqual(
            (row.actor_id, row.patient_id, row.action, row.resource, row.outcome),
            (self.doctor.pk, self.patient.pk, "view", "documents-detail", "allowed"),
        )


class DoctorScopeViewTests(RecordingTestBase):
    """Views that read the doctor's whole scope directly (not through resolve_patient_scope) still record it."""

    CLINICAL = ("clinical-summary", "clinical-priorities", "clinical-imaging-queue", "clinical-preconsultation")
    URLS = {
        "clinical-summary": "/api/v1/clinical/summary",
        "clinical-priorities": "/api/v1/clinical/priorities",
        "clinical-imaging-queue": "/api/v1/clinical/imaging-queue",
        "clinical-preconsultation": "/api/v1/clinical/preconsultation",
        "dashboard-overview": "/api/v1/dashboard/overview",
    }

    def setUp(self):
        super().setUp()
        PatientDoctorLink.objects.create(patient=self.other, doctor=self.doctor)

    def get(self, user, name):
        client = APIClient()
        client.force_authenticate(user=user)
        return client.get(self.URLS[name])

    def test_doctor_reads_write_one_row_per_patient(self):
        for name in self.URLS:
            with self.subTest(view=name):
                AuditEvent.objects.all().delete()
                self.assertEqual(self.get(self.doctor, name).status_code, 200)
                rows = self.rows()
                self.assertEqual(sorted(r.patient_id for r in rows), sorted([self.patient.pk, self.other.pk]))
                self.assertEqual({(r.actor_id, r.action, r.resource, r.outcome) for r in rows}, {(self.doctor.pk, "view", name, "allowed")})

    def test_other_roles_write_nothing_from_this_path(self):
        for user in (self.patient, self.caregiver):
            for name in self.URLS:
                with self.subTest(role=user.role, view=name):
                    self.get(user, name)
                    self.assertEqual(self.rows(), [])

    def test_doctor_without_patients_writes_nothing(self):
        lonely = User.objects.create_user(username="lonely-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=lonely, is_verified=True)
        for name in self.URLS:
            with self.subTest(view=name):
                self.assertEqual(self.get(lonely, name).status_code, 200)
                self.assertEqual(self.rows(), [])


class WellnessPlanDetailTests(RecordingTestBase):
    def setUp(self):
        super().setUp()
        PatientDoctorLink.objects.create(patient=self.other, doctor=self.doctor)
        self.plan = WeeklyWellnessPlan.objects.create(
            patient=self.patient, week_start=date(2026, 10, 12), status=WeeklyWellnessPlan.Status.READY
        )

    def get(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client.get(f"/api/v1/nutrition/wellness-plan/{self.plan.pk}")

    def test_a_third_party_records_only_the_plans_patient(self):
        for user in (self.doctor, self.caregiver):
            with self.subTest(role=user.role):
                AuditEvent.objects.all().delete()
                self.assertEqual(self.get(user).status_code, 200)
                (row,) = self.rows()
                self.assertEqual(
                    (row.actor_id, row.patient_id, row.resource, row.outcome),
                    (user.pk, self.patient.pk, "wellness-plan-detail", "allowed"),
                )

    def test_the_patient_reading_their_own_plan_writes_nothing(self):
        self.assertEqual(self.get(self.patient).status_code, 200)
        self.assertEqual(self.rows(), [])

    def test_a_plan_outside_the_scope_is_not_found_and_denied(self):
        outsider = User.objects.create_user(username="out-doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=outsider, is_verified=True)
        self.assertEqual(self.get(outsider).status_code, 404)
        (row,) = self.rows()
        self.assertEqual((row.actor_id, row.patient_id, row.outcome), (outsider.pk, self.patient.pk, "denied"))
