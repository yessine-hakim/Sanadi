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
from coordination.policy import DIGEST_TITLE, LEVELS, roles_payload, select, urgent_title, urgent_title_key
from core.ai_tasks import enqueue_after_commit
from monitoring.models import HealthAlert
from notifications import outbox
from psychology.models import PsychologyProfile
from users.models import PatientCaregiverLink, PatientDoctorLink


CASE_KINDS = ("crisis", "review_requested")  # signals that open a doctor case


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
        _finish(run, CoordinationRun.Status.SUPERSEDED)
        raise
    except Exception as exc:
        run.error = type(exc).__name__  # never str(exc): it can carry patient data or URLs
        _finish(run, CoordinationRun.Status.FAILED, "error")
        raise
    return run


def _finish(run: CoordinationRun, status: str, *fields: str) -> None:
    run.status, run.finished_at = status, timezone.now()  # not the run's reference `now`, which predates started_at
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
        _finish(run, CoordinationRun.Status.NOTHING_TO_SEND)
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
            safety = templates.TEXT[("crisis", "patient")]
            crisis = any(s.kind == "crisis" for s in signals)
            if crisis and source == "llm" and texts["patient"] and safety not in texts["patient"]:
                texts["patient"] = f"{texts['patient']} {safety}"  # the model may drop it; the patient must see it
            low_line = templates.TEXT[("glucose_low", "patient")]
            low = any(s.kind == "glucose_low" for s in signals)
            if low and source == "llm" and texts["patient"] and low_line not in texts["patient"]:
                texts["patient"] = f"{texts['patient']} {low_line}"  # the patient must always be told what to do
            no_doctor = templates.TEXT[("no_doctor", "patient")]
            case = any(s.kind in CASE_KINDS for s in signals)
            if doctor is None and case and texts["patient"] and no_doctor not in texts["patient"]:
                texts["patient"] = f"{texts['patient']} {no_doctor}"
            batches.append((urgency, signals, texts))
            sources.add(source)

    ids = [s.pk for s in urgent + notable]
    with transaction.atomic():
        if any(s.sent_at for s in CoordinationSignal.objects.select_for_update().filter(pk__in=ids)):
            raise Superseded
        sent = queued = 0
        for urgency, signals, texts in batches:
            title, severity = (urgent_title(signals), "critical") if urgency == "urgent" else (DIGEST_TITLE, "info")
            for audience in ("patient", "doctor"):
                if texts[audience]:
                    HealthAlert.objects.create(
                        patient=patient, title=title, message=texts[audience], severity=severity,
                        status="active", triggered_at=now, agent_audience=audience, run=run,
                    )
                    sent += 1
            if texts["caregiver"]:
                for caregiver in caregivers:
                    FamilyUpdate.objects.create(
                        patient=patient, caregiver=caregiver, summary=texts["caregiver"], source="agent"
                    )
                    sent += 1
            queued += outbox.queue(
                run, patient, title_key=urgent_title_key(signals) if urgency == "urgent" else "digest",
                audiences={a for a in ("patient", "doctor", "caregiver") if texts[a]},
                caregivers=caregivers, case=any(s.kind in CASE_KINDS for s in signals),
            )
            for s in signals:
                if s.kind in CASE_KINDS:
                    CrisisEscalation.objects.create(
                        patient=patient, physician=doctor, status="open", kind=s.kind, run=run,
                        crisis_event_id=s.key if s.kind == "crisis" else None,
                        summary=texts["doctor"] or templates.TEXT[(s.kind, "doctor")],
                    )
        if any(s.kind in CASE_KINDS for s in urgent + notable):
            # An open case always means a locked patient: a close may have cleared the lock since FastAPI set it.
            # Lock order: signals, then profile; update_case takes profile then case, so the two cannot cycle.
            # No profile row means nothing to lock (FastAPI creates it on the first session).
            PsychologyProfile.objects.filter(user=patient).update(physician_review_required=True)
        if queued:
            from notifications.tasks import send_pending  # lazy: tasks import models that import this app

            enqueue_after_commit(send_pending)
        CoordinationSignal.objects.filter(pk__in=ids).update(sent_at=now, run=run)
        run.messages_sent = sent
        run.composed_by = "template" if "template" in sources else "llm"
        _finish(run, CoordinationRun.Status.SENT, "messages_sent", "composed_by")
