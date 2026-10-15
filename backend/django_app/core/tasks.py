from __future__ import annotations

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from documents.models import MedicalDocument
from nutrition.models import WeeklyWellnessPlan

logger = logging.getLogger(__name__)

# Best effort: a job that retries with backoff can outlive 15 minutes; if it later finishes, its final write wins.
STUCK_AFTER = timedelta(minutes=15)


@shared_task(name="jobs.fail_stuck")
def fail_stuck() -> dict:
    """Fail jobs left pending (or regenerating a day) past the task time limit, e.g. after a lost enqueue or worker crash."""
    now = timezone.now()
    cutoff = now - STUCK_AFTER
    # Regenerations first and only on non-pending plans, so a stale pending plan is counted once, as a plan.
    regenerations = (
        WeeklyWellnessPlan.objects.filter(regenerating_day__isnull=False, updated_at__lt=cutoff)
        .exclude(status=WeeklyWellnessPlan.Status.PENDING)
        .update(regenerating_day=None, generation_error="Regeneration timed out.", updated_at=now)
    )
    pending = WeeklyWellnessPlan.objects.filter(status=WeeklyWellnessPlan.Status.PENDING, updated_at__lt=cutoff)
    swept = {"generation_error": "Generation timed out.", "regenerating_day": None, "updated_at": now}
    # A plan generated before keeps its content visible (READY); a never-generated one is FAILED.
    plans = pending.filter(generated_at__isnull=False).update(status=WeeklyWellnessPlan.Status.READY, **swept)
    plans += pending.filter(generated_at__isnull=True).update(status=WeeklyWellnessPlan.Status.FAILED, **swept)
    documents = MedicalDocument.objects.filter(
        processing_status=MedicalDocument.ProcessingStatus.PENDING, updated_at__lt=cutoff
    ).update(
        processing_status=MedicalDocument.ProcessingStatus.FAILED,
        error_message="Processing timed out.",
        updated_at=now,
    )
    counts = {"documents": documents, "plans": plans, "regenerations": regenerations}
    if any(counts.values()):
        logger.warning("failed stuck jobs: %s", counts)
    return counts
