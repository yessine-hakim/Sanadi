from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from coordination.tests.factories import make_doctor, make_patient
from documents.models import MedicalDocument
from monitoring.models import GlycemicStatus, PatientLabResult

TRIGGER = "monitoring.management.commands.backfill_glycemic_status.trigger_fusion_refresh"


def backfill(*args) -> str:
    out = StringIO()
    call_command("backfill_glycemic_status", *args, stdout=out)
    return out.getvalue()


class BackfillGlycemicStatusTests(TestCase):
    def setUp(self):
        self.a, self.b = make_patient(), make_patient()
        self.doctor = make_doctor()
        doc = MedicalDocument.objects.create(
            patient=self.a, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
        )
        PatientLabResult.objects.create(
            patient=self.a, source_document=doc, test_name="HbA1c", value="6.0", numeric_value=6.0, unit="%",
            observed_at=timezone.now(),
        )

    def test_upserts_a_row_per_patient_without_pinging_fastapi_and_is_idempotent(self):
        with patch(TRIGGER) as trigger:
            self.assertIn("for 2 patients", backfill())
            self.assertIn("for 2 patients", backfill())
        trigger.assert_not_called()
        rows = dict(GlycemicStatus.objects.values_list("patient_id", "category"))
        self.assertEqual(rows, {self.a.pk: "prediabetes", self.b.pk: "insufficient"})

    def test_ping_asks_fastapi_per_patient(self):
        with patch(TRIGGER) as trigger:
            backfill("--ping")
        self.assertEqual(sorted(c.args[0] for c in trigger.call_args_list), sorted([self.a.pk, self.b.pk]))
