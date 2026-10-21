"""One coordination run: detect, select, compose, then send once under a row lock."""
from __future__ import annotations

from datetime import datetime

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from carecircle.models import FamilyUpdate
from clinical.models import CrisisEscalation
from coordination import templates
from coordination.compose import compose
from coordination.detectors import detect_all
from coordination.models import CoordinationRun, CoordinationSignal
from coordination.policy import DIGEST_TITLE, LEVELS, roles_payload, select, urgent_title
from monitoring.models import HealthAlert
from users.models import PatientCaregiverLink, PatientDoctorLink


class Superseded(Exception):
    """Another run sent some of the selected signals first."""


def evaluate(patient_id: int, reason: str, *, now: datetime | None = None) -> CoordinationRun:
    now = now or timezone.now()
    patient = get_user_model().objects.get(pk=patient_id)
    run = CoordinationRun.objects.create(patient=patient, reason=reason)
    try:
        _run(run, patient, reason, now)
    # Both writes happen here, outside the rolled-back atomic block, so they persist.
    except Superseded:
        _finish(run, CoordinationRun.Status.SUPERSEDED, now)
        raise
    except Exception as exc:
        run.error = type(exc).__name__  # never str(exc): it can carry patient data or URLs
        _finish(run, CoordinationRun.Status.FAILED, now, "error")
        raise
    return run


def _finish(run: CoordinationRun, status: str, now: datetime, *fields: str) -> None:
    run.status, run.finished_at = status, now
    run.save(update_fields=["status", "finished_at", *fields])


def _run(run: CoordinationRun, patient, reason: str, now: datetime) -> None:
    for found in detect_all(patient, now):
        CoordinationSignal.objects.get_or_create(
            patient=patient, kind=found.kind, key=found.key,
            defaults={"level": LEVELS[found.kind], "facts": found.facts},
        )
    unsent = list(CoordinationSignal.objects.filter(patient=patient, sent_at__isnull=True).order_by("id"))
    urgent, notable = select(unsent, reason)
    if not urgent and not notable:
        _finish(run, CoordinationRun.Status.NOTHING_TO_SEND, now)
        return

    link = PatientDoctorLink.objects.filter(patient=patient).select_related("doctor").order_by("id").first()
    doctor = link.doctor if link else None
    caregivers = [
        cl.caregiver
        for cl in PatientCaregiverLink.objects.filter(patient=patient, status="accepted").select_related("caregiver")
    ]
    batches, sources = [], set()
    for urgency, signals in (("urgent", urgent), ("digest", notable)):
        if signals:
            roles = roles_payload(signals, has_doctor=doctor is not None, has_caregivers=bool(caregivers))
            texts, source = compose(patient.pk, urgency, roles)
            batches.append((urgency, signals, texts))
            sources.add(source)

    ids = [s.pk for s in urgent + notable]
    with transaction.atomic():
        if any(s.sent_at for s in CoordinationSignal.objects.select_for_update().filter(pk__in=ids)):
            raise Superseded
        sent = 0
        for urgency, signals, texts in batches:
            title, severity = (urgent_title(signals), "critical") if urgency == "urgent" else (DIGEST_TITLE, "info")
            for audience in ("patient", "doctor"):
                if texts[audience]:
                    HealthAlert.objects.create(
                        patient=patient, title=title, message=texts[audience], severity=severity,
                        status="active", triggered_at=now, agent_audience=audience,
                    )
                    sent += 1
            if texts["caregiver"]:
                for caregiver in caregivers:
                    FamilyUpdate.objects.create(
                        patient=patient, caregiver=caregiver, summary=texts["caregiver"], source="agent"
                    )
                    sent += 1
            for s in signals:
                if s.kind == "crisis":
                    CrisisEscalation.objects.create(
                        patient=patient, physician=doctor, status="open",
                        summary=texts["doctor"] or templates.TEXT[("crisis", "doctor")],
                    )
        CoordinationSignal.objects.filter(pk__in=ids).update(sent_at=now, run=run)
        run.messages_sent = sent
        run.composed_by = "template" if "template" in sources else "llm"
        _finish(run, CoordinationRun.Status.SENT, now, "messages_sent", "composed_by")
