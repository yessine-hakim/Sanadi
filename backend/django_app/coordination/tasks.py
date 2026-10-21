from __future__ import annotations

from celery import shared_task
from django.contrib.auth import get_user_model

from coordination import service
from core.ai_tasks import AI_TASK_OPTIONS
from users.models import UserRole


@shared_task(name="coordination.evaluate", **AI_TASK_OPTIONS)
def evaluate_task(self, patient_id: int, reason: str = "event") -> None:
    # Other errors are not retried: detectors are DB-only, compose falls back, and the digest re-detects.
    try:
        service.evaluate(patient_id, reason)
    except service.Superseded:
        raise self.retry(countdown=60)


@shared_task(name="coordination.digest_all")
def digest_all() -> int:
    ids = list(
        get_user_model().objects.filter(role=UserRole.PATIENT, is_active=True).values_list("pk", flat=True)
    )
    for pk in ids:
        evaluate_task.delay(pk, "digest")
    return len(ids)
