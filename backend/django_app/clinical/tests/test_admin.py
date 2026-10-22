from __future__ import annotations

from unittest import mock

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from clinical.admin import CrisisEscalationAdmin
from clinical.models import CrisisEscalation
from coordination.tests.factories import make_patient
from psychology.models import PsychologyCrisisEvent, PsychologyProfile


class CloseCasesActionTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("root", "root@example.com", "x")
        self.request = RequestFactory().post("/admin/clinical/crisisescalation/")
        self.request.user = self.admin
        self.model_admin = CrisisEscalationAdmin(CrisisEscalation, admin.site)
        self.patient = make_patient()
        self.event = PsychologyCrisisEvent.objects.create(patient=self.patient, probability=0.9, action_taken="x")
        self.case = CrisisEscalation.objects.create(
            patient=self.patient, kind="crisis", summary="Crisis", crisis_event=self.event
        )
        self.closed = CrisisEscalation.objects.create(patient=self.patient, summary="old", status="closed")
        self.profile = PsychologyProfile.objects.create(user=self.patient, physician_review_required=True)

    def test_close_action_runs_case_close_side_effects(self):
        queryset = CrisisEscalation.objects.filter(pk__in=[self.case.pk, self.closed.pk])
        with mock.patch.object(self.model_admin, "message_user") as message_user:
            self.model_admin.close_cases(self.request, queryset)
        self.case.refresh_from_db(); self.event.refresh_from_db(); self.profile.refresh_from_db()
        assert (self.case.status, self.case.closed_by, self.case.resolution_note) == (
            "closed", self.admin, "Closed in Django admin"
        )
        assert self.event.acknowledged_at is not None
        assert not self.profile.physician_review_required
        message_user.assert_called_once_with(self.request, "Closed 1 case(s); skipped 1 already closed.")

    def test_close_fields_are_read_only(self):
        readonly = self.model_admin.get_readonly_fields(self.request, self.case)
        assert {"status", "closed_at", "closed_by", "resolution_note"} <= set(readonly)
        assert "close_cases" in self.model_admin.get_actions(self.request)
