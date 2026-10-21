from __future__ import annotations

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase

from coordination.models import CoordinationRun, CoordinationSignal

from .factories import make_caregiver, make_doctor, make_patient, link_caregiver, link_doctor


class CoordinationSignalTests(TestCase):
    def test_signal_is_unique_per_patient_kind_key(self):
        p = make_patient()
        CoordinationSignal.objects.create(patient=p, kind="crisis", level="urgent", key="a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CoordinationSignal.objects.create(patient=p, kind="crisis", level="urgent", key="a")

    def test_same_key_for_another_kind_is_allowed(self):
        p = make_patient()
        CoordinationSignal.objects.create(patient=p, kind="crisis", level="urgent", key="a")
        CoordinationSignal.objects.create(patient=p, kind="risk_up", level="notable", key="a")
        self.assertEqual(p.coordination_signals.count(), 2)

    def test_run_is_set_null_when_the_run_is_deleted(self):
        p = make_patient()
        run = CoordinationRun.objects.create(patient=p, reason="event")
        sig = CoordinationSignal.objects.create(patient=p, kind="crisis", level="urgent", key="a", run=run)
        run.delete()
        sig.refresh_from_db()
        self.assertIsNone(sig.run)

    def test_run_defaults(self):
        run = CoordinationRun.objects.create(patient=make_patient(), reason="digest")
        self.assertEqual((run.status, run.composed_by, run.messages_sent), ("running", "", 0))
        self.assertIsNone(run.finished_at)


class FactoryTests(TestCase):
    def test_roles_and_links(self):
        p, d, c = make_patient(), make_doctor(), make_caregiver()
        self.assertEqual((p.role, d.role, c.role), ("patient", "doctor", "caregiver"))
        self.assertEqual(link_doctor(p, d).doctor, d)
        self.assertEqual(link_caregiver(p, c).status, "accepted")


class CoordinationAdminTests(TestCase):
    def test_admin_is_read_only(self):
        request = RequestFactory().get("/admin/")
        request.user = get_user_model().objects.create_superuser(username="co-admin", password="x", email="a@example.com")
        for model in (CoordinationSignal, CoordinationRun):
            ma = admin.site._registry[model]
            self.assertFalse(ma.has_add_permission(request))
            self.assertFalse(ma.has_change_permission(request))
            self.assertFalse(ma.has_delete_permission(request))
            self.assertTrue(ma.has_view_permission(request))
