from __future__ import annotations

from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core.celery import app
from core.tasks import fail_stuck
from documents.models import MedicalDocument
from nutrition.models import WeeklyWellnessPlan

User = get_user_model()
STALE = timedelta(minutes=16)
FRESH = timedelta(minutes=5)


class FailStuckTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="stuck-pat", password="x", role="patient")

    def _doc(self, status=MedicalDocument.ProcessingStatus.PENDING, age=STALE) -> MedicalDocument:
        doc = MedicalDocument.objects.create(
            patient=self.patient,
            uploaded_by=self.patient,
            original_filename="scan.pdf",
            mime_type="application/pdf",
            storage_path="patient_1/scan.pdf",
            processing_status=status,
        )
        MedicalDocument.objects.filter(pk=doc.pk).update(updated_at=timezone.now() - age)
        return doc

    def _plan(self, status=WeeklyWellnessPlan.Status.PENDING, age=STALE, regenerating_day=None, week=12, generated_at=None):
        plan = WeeklyWellnessPlan.objects.create(
            patient=self.patient,
            week_start=date(2026, 10, week),
            status=status,
            regenerating_day=regenerating_day,
            generated_at=generated_at,
        )
        WeeklyWellnessPlan.objects.filter(pk=plan.pk).update(updated_at=timezone.now() - age)
        return plan

    def test_task_is_registered_and_scheduled(self) -> None:
        app.loader.import_default_modules()  # runs the autodiscovery the worker relies on
        self.assertIn("jobs.fail_stuck", app.tasks)
        self.assertEqual(
            settings.CELERY_BEAT_SCHEDULE["fail-stuck-jobs"],
            {"task": "jobs.fail_stuck", "schedule": 300.0},
        )

    def test_old_pending_document_fails(self) -> None:
        doc = self._doc()
        counts = fail_stuck()
        doc.refresh_from_db()
        self.assertEqual(doc.processing_status, MedicalDocument.ProcessingStatus.FAILED)
        self.assertEqual(doc.error_message, "Processing timed out.")
        self.assertGreater(doc.updated_at, timezone.now() - FRESH)
        self.assertEqual(counts, {"documents": 1, "plans": 0, "regenerations": 0})

    def test_recent_pending_untouched(self) -> None:
        doc = self._doc(age=FRESH)
        plan = self._plan(age=FRESH, regenerating_day=None)
        ready = self._plan(status=WeeklyWellnessPlan.Status.READY, age=FRESH, regenerating_day=3, week=19)
        counts = fail_stuck()
        doc.refresh_from_db()
        plan.refresh_from_db()
        ready.refresh_from_db()
        self.assertEqual(doc.processing_status, MedicalDocument.ProcessingStatus.PENDING)
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.PENDING)
        self.assertEqual(ready.regenerating_day, 3)
        self.assertEqual(counts, {"documents": 0, "plans": 0, "regenerations": 0})

    def test_old_pending_plan_fails(self) -> None:
        plan = self._plan()
        counts = fail_stuck()
        plan.refresh_from_db()
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.FAILED)
        self.assertEqual(plan.generation_error, "Generation timed out.")
        self.assertEqual(counts, {"documents": 0, "plans": 1, "regenerations": 0})

    def test_old_pending_plan_with_prior_content_goes_back_to_ready(self) -> None:
        plan = self._plan(generated_at=timezone.now() - timedelta(days=1))
        counts = fail_stuck()
        plan.refresh_from_db()
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.READY)
        self.assertEqual(plan.generation_error, "Generation timed out.")
        self.assertEqual(counts, {"documents": 0, "plans": 1, "regenerations": 0})

    def test_stale_regenerating_day_cleared(self) -> None:
        plan = self._plan(status=WeeklyWellnessPlan.Status.READY, regenerating_day=2)
        counts = fail_stuck()
        plan.refresh_from_db()
        self.assertIsNone(plan.regenerating_day)
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.READY)
        self.assertEqual(plan.generation_error, "Regeneration timed out.")
        self.assertEqual(counts, {"documents": 0, "plans": 0, "regenerations": 1})

    def test_pending_plan_with_stale_regeneration_counted_once(self) -> None:
        plan = self._plan(regenerating_day=4)
        counts = fail_stuck()
        plan.refresh_from_db()
        self.assertEqual(plan.status, WeeklyWellnessPlan.Status.FAILED)
        self.assertEqual(plan.generation_error, "Generation timed out.")
        self.assertIsNone(plan.regenerating_day)
        self.assertEqual(counts, {"documents": 0, "plans": 1, "regenerations": 0})

    def test_completed_rows_untouched(self) -> None:
        doc = self._doc(status=MedicalDocument.ProcessingStatus.COMPLETED)
        failed_doc = self._doc(status=MedicalDocument.ProcessingStatus.FAILED)
        ready = self._plan(status=WeeklyWellnessPlan.Status.READY)
        failed = self._plan(status=WeeklyWellnessPlan.Status.FAILED, week=19)
        counts = fail_stuck()
        for row in (doc, failed_doc, ready, failed):
            row.refresh_from_db()
            self.assertLess(row.updated_at, timezone.now() - timedelta(minutes=15))
        doc.refresh_from_db()
        ready.refresh_from_db()
        self.assertEqual(doc.processing_status, MedicalDocument.ProcessingStatus.COMPLETED)
        self.assertEqual(doc.error_message, "")
        self.assertEqual(ready.generation_error, "")
        self.assertEqual(counts, {"documents": 0, "plans": 0, "regenerations": 0})

    def test_second_run_changes_nothing(self) -> None:
        self._doc()
        self._plan()
        self.assertEqual(fail_stuck(), {"documents": 1, "plans": 1, "regenerations": 0})
        self.assertEqual(fail_stuck(), {"documents": 0, "plans": 0, "regenerations": 0})
