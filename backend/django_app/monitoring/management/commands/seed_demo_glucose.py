"""Seed glucose readings and 12 months of labs for patient.synthetic.1 to .3 (see the D1 spec, "Demo data").

Deterministic and relative to now, so it can be re-run before each demo. A re-run replaces only the
`demo` readings and the labs on the seed's own document. Health values are never printed."""
import math
import random
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from documents.models import MedicalDocument
from monitoring.glycemic_service import update_glycemic_status
from monitoring.models import GlucoseReading, PatientLabResult
from users.models import PatientProfile, User

DAYS = 30
CTX = GlucoseReading.Context
# Meter readings: (hour of day, context, offset in mg/dL from the patient's base level).
METER_SLOTS = [(7.0, CTX.FASTING, -20), (12.5, CTX.BEFORE_MEAL, 0), (15.0, CTX.AFTER_MEAL, 55), (21.5, CTX.BEDTIME, 10)]

# (test name, unit, [(days ago, value)]) per patient, newest last.
HBA1C = "Hémoglobine glyquée (HbA1c)"
LABS = {
    1: [(HBA1C, "%", [(365, 6.9), (274, 6.7), (183, 6.8), (91, 6.9), (14, 6.8)])],
    2: [
        (HBA1C, "%", [(365, 7.9), (274, 8.2), (91, 8.8), (14, 9.2)]),
        ("HbA1c", "mmol/mol", [(183, 69)]),
        ("LDL cholestérol", "g/L", [(365, 1.45), (183, 1.38), (14, 1.3)]),
    ],
    3: [
        (HBA1C, "%", [(365, 9.1), (274, 8.6), (183, 8.1), (91, 7.7), (14, 7.4)]),
        ("DFG (eGFR)", "mL/min/1.73m2", [(365, 62), (183, 66), (14, 70)]),
        ("Créatinine", "µmol/L", [(365, 105), (183, 98), (14, 92)]),
        ("Triglycérides", "mmol/L", [(365, 2.4), (183, 2.1), (14, 1.8)]),
    ],
}


def monitor_readings(rng, now):
    """Every 15 minutes for 30 days; lower overnight, higher after meals. Floor 60 so only the fixed low is under 54."""
    out = []
    for i in range(DAYS * 96):
        at = now - timedelta(minutes=15 * i)
        h = timezone.localtime(at).hour + timezone.localtime(at).minute / 60
        meals = sum(95 * math.exp(-(((h - m) / 1.5) ** 2)) for m in (8.0, 13.0, 19.5))
        level = 125 + meals - (14 if h < 6 else 0) + rng.gauss(0, 22)
        out.append((at, max(60, round(level)), CTX.FASTING if 6 <= h < 6.25 else CTX.OTHER))
    return out


def meter_readings(rng, now, base_start, base_end, sd, floor=70):
    """3-4 readings a day; the base level moves linearly from base_start (30 days ago) to base_end (now)."""
    out = []
    for day in range(DAYS, -1, -1):
        base = base_start + (base_end - base_start) * (DAYS - day) / DAYS
        slots = METER_SLOTS if rng.random() < 0.5 else METER_SLOTS[:3]
        for hour, ctx, offset in slots:
            at = (now - timedelta(days=day)).replace(hour=int(hour), minute=int(hour % 1 * 60) + rng.randrange(0, 20), second=0, microsecond=0)
            if at <= now:
                out.append((at, max(floor, min(400, round(base + offset + rng.gauss(0, sd)))), ctx))
    return out


class Command(BaseCommand):
    help = "Seed demo glucose readings and labs for patient.synthetic.1 to 3 (run generate_synthetic_datasets first)."

    def handle(self, *args, **options):
        users = {n: User.objects.filter(username=f"patient.synthetic.{n}").first() for n in (1, 2, 3)}
        missing = [f"patient.synthetic.{n}" for n, u in users.items() if u is None]
        if missing:
            raise CommandError(f"Missing {', '.join(missing)}: run generate_synthetic_datasets first.")

        now = timezone.now()
        rng = random.Random(2026)
        readings = {
            1: monitor_readings(rng, now),
            2: meter_readings(rng, now, 215, 225, 40),
            3: meter_readings(rng, now, 190, 125, 25),
        }
        # Patient 1's one severe low, 8 hours ago, in place of that slot's grid reading.
        low_at = now - timedelta(hours=8)
        readings[1] = [r for r in readings[1] if r[0] != low_at] + [(low_at, 48, CTX.OTHER)]

        with transaction.atomic():
            for n, user in users.items():
                GlucoseReading.objects.filter(patient=user, source=GlucoseReading.Source.DEMO).delete()
                GlucoseReading.objects.bulk_create(
                    [
                        GlucoseReading(patient=user, mg_dl=mg, measured_at=at, context=ctx, source=GlucoseReading.Source.DEMO)
                        for at, mg, ctx in readings[n]
                    ],
                    batch_size=1000,
                )
                doc, _ = MedicalDocument.objects.get_or_create(
                    patient=user,
                    storage_path=f"demo/patient_{user.pk}/labs.pdf",
                    defaults={
                        "original_filename": "demo-lab-history.pdf",
                        "mime_type": "application/pdf",
                        "processing_status": MedicalDocument.ProcessingStatus.COMPLETED,
                    },
                )
                PatientLabResult.objects.filter(source_document=doc).delete()
                PatientLabResult.objects.bulk_create(
                    [
                        PatientLabResult(
                            patient=user, source_document=doc, test_name=name, value=str(value),
                            numeric_value=value, unit=unit, observed_at=now - timedelta(days=days_ago),
                        )
                        for name, unit, points in LABS[n]
                        for days_ago, value in points
                    ],
                    batch_size=1000,
                )
                PatientProfile.objects.get_or_create(user=user)  # diabetes_type defaults to type 2
                update_glycemic_status(user.pk)  # the row FastAPI reads; no ping
        self.stdout.write(f"Seeded demo glucose and labs: {sum(len(r) for r in readings.values())} readings, 3 patients.")
