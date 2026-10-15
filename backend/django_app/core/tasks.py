from __future__ import annotations

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from documents.models import MedicalDocument
from nutrition.models import WeeklyWellnessPlan

logger = logging.getLogger(__name__)

STUCK_AFTER = timedelta(minutes=15)  # above the 900 s task time limit, so a live job is never swept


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
    plans = WeeklyWellnessPlan.objects.filter(
        status=WeeklyWellnessPlan.Status.PENDING, updated_at__lt=cutoff
    ).update(
        status=WeeklyWellnessPlan.Status.FAILED,
        generation_error="Generation timed out.",
        regenerating_day=None,
        updated_at=now,
    )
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
