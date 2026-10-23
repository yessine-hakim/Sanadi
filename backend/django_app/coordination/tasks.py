from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.contrib.auth import get_user_model
from django.utils import timezone

from coordination import service
from coordination.models import CoordinationSignal
from coordination.detectors import glucose_hour_key
from coordination.policy import GLUCOSE_LOW_WINDOW, LOOKBACK_DAYS
from core.ai_tasks import AI_TASK_OPTIONS
from monitoring.glucose import SEVERE_LOW
from monitoring.models import GlucoseReading
from psychology.models import PsychologyCrisisEvent, PsychologyProfile
from users.models import UserRole


@shared_task(name="coordination.evaluate", **AI_TASK_OPTIONS)
def evaluate_task(self, patient_id: int, reason: str = "event") -> None:
    # Other errors are not retried: detectors are DB-only, compose falls back, and the digest re-detects.
    try:
        service.evaluate(patient_id, reason)
    except service.Superseded:
        raise self.retry(countdown=60)


def _sent_keys(kind: str) -> set[str]:
    return set(CoordinationSignal.objects.filter(kind=kind, sent_at__isnull=False).values_list("key", flat=True))


@shared_task(name="coordination.urgent_sweep")
def urgent_sweep() -> int:
    # Backstop for a lost or failed event enqueue: re-evaluate patients whose urgent work was never sent.
    sent_crisis, sent_review = _sent_keys("crisis"), _sent_keys("review_requested")
    # Hour keys repeat across patients, so a sent low is matched per patient.
    sent_low = set(
        CoordinationSignal.objects.filter(kind="glucose_low", sent_at__isnull=False).values_list("patient_id", "key")
    )
    since = timezone.now() - timedelta(days=LOOKBACK_DAYS)
    ids = {
        e.patient_id
        for e in PsychologyCrisisEvent.objects.filter(acknowledged_at__isnull=True, created_at__gte=since)
        if str(e.id) not in sent_crisis
    }
    ids |= {
        p.user_id
        for p in PsychologyProfile.objects.filter(physician_review_requested_at__isnull=False)
        if p.physician_review_requested_at.isoformat() not in sent_review
    }
    ids |= {
        patient_id
        for patient_id, at in GlucoseReading.objects.filter(
            mg_dl__lt=SEVERE_LOW, measured_at__gte=timezone.now() - GLUCOSE_LOW_WINDOW
        ).values_list("patient_id", "measured_at")
        if (patient_id, glucose_hour_key(at)) not in sent_low
    }
    for pk in ids:
        evaluate_task.delay(pk, "event")
    return len(ids)


@shared_task(name="coordination.digest_all")
def digest_all() -> int:
    ids = list(
        get_user_model().objects.filter(role=UserRole.PATIENT, is_active=True).values_list("pk", flat=True)
    )
    for pk in ids:
        evaluate_task.delay(pk, "digest")
    return len(ids)
