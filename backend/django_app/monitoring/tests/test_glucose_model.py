from __future__ import annotations

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from coordination.tests.factories import make_patient
from monitoring.models import GlucoseReading


class GlucoseReadingModelTests(TestCase):
    def setUp(self) -> None:
        self.patient = make_patient()
        self.now = timezone.now()

    def test_duplicate_reading_rejected(self) -> None:
        GlucoseReading.objects.create(patient=self.patient, mg_dl=110, measured_at=self.now)
        with self.assertRaises(IntegrityError), transaction.atomic():
            GlucoseReading.objects.create(patient=self.patient, mg_dl=110, measured_at=self.now)

    def test_range_validation(self) -> None:
        for bad in (19, 601):
            with self.assertRaises(ValidationError):
                GlucoseReading(patient=self.patient, mg_dl=bad, measured_at=self.now).full_clean()
        for ok in (20, 600):
            GlucoseReading(patient=self.patient, mg_dl=ok, measured_at=self.now).full_clean()

    def test_defaults(self) -> None:
        r = GlucoseReading.objects.create(patient=self.patient, mg_dl=100, measured_at=self.now)
        self.assertEqual(r.context, GlucoseReading.Context.OTHER)
        self.assertEqual(r.source, GlucoseReading.Source.MANUAL)
        self.assertIsNone(r.import_batch)

    def test_default_order_newest_first(self) -> None:
        old = GlucoseReading.objects.create(patient=self.patient, mg_dl=100, measured_at=self.now - timedelta(hours=2))
        new = GlucoseReading.objects.create(patient=self.patient, mg_dl=120, measured_at=self.now)
        self.assertEqual(list(GlucoseReading.objects.all()), [new, old])
