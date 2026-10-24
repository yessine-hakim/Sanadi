"""Create or update the stored ADA glycemic status row for every patient (run once after migrate).

Patients who had no event since the feature shipped have no row, so FastAPI reads them as insufficient.
Upsert only, so it is safe to re-run; `--ping` also asks FastAPI to recompute each patient's tier."""
from django.core.management.base import BaseCommand

from monitoring.glycemic_service import update_glycemic_status
from monitoring.risk_refresh import trigger_fusion_refresh
from users.models import User, UserRole


class Command(BaseCommand):
    help = "Backfill the ADA glycemic status row for every patient."

    def add_arguments(self, parser):
        parser.add_argument("--ping", action="store_true", help="Also ask FastAPI to recompute each patient's tier.")

    def handle(self, *args, ping: bool = False, **options):
        ids = list(User.objects.filter(role=UserRole.PATIENT).values_list("pk", flat=True))
        for patient_id in ids:
            update_glycemic_status(patient_id)
            if ping:
                trigger_fusion_refresh(patient_id)  # best effort: logs and returns on any FastAPI error
        self.stdout.write(f"Backfilled ADA status for {len(ids)} patients.")
