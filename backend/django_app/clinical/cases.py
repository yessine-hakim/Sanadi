"""Doctor actions on crisis and review-requested cases."""
from __future__ import annotations

from datetime import datetime

from django.db import transaction
from django.utils import timezone

from monitoring.models import HealthAlert
from psychology.models import PsychologyCrisisEvent, PsychologyProfile

from .models import CrisisEscalation

OPEN_STATUSES = (CrisisEscalation.Status.OPEN, CrisisEscalation.Status.IN_REVIEW)


class InvalidTransition(Exception):
    pass


class AlreadyClosed(Exception):
    pass


def case_payload(case: CrisisEscalation) -> dict:
    physician = case.physician
    return {
        "id": case.pk,
        "patient_id": case.patient_id,
        "patient_name": case.patient.username,
        "kind": case.kind,
        "status": case.status,
        "summary": case.summary,
        "physician_name": (physician.get_full_name() or physician.username) if physician else None,
        "created_at": case.created_at,
    }


def update_case(case_id: int, user, status: str, note: str, *, now: datetime | None = None) -> CrisisEscalation:
    if status not in (CrisisEscalation.Status.IN_REVIEW, CrisisEscalation.Status.CLOSED):
        raise InvalidTransition(f"Cannot move a case to {status!r}.")
    now = now or timezone.now()
    with transaction.atomic():
        # Lock order: patient's profile, then the case. Closes for one patient queue up here, so each sees the
        # other's committed close when it checks for remaining open cases. No profile row means nothing to unlock.
        patient_id = CrisisEscalation.objects.values_list("patient_id", flat=True).get(pk=case_id)
        list(PsychologyProfile.objects.select_for_update().filter(user_id=patient_id))
        case = CrisisEscalation.objects.select_for_update(of=("self",)).select_related("patient", "physician").get(pk=case_id)
        if case.status == CrisisEscalation.Status.CLOSED:
            raise AlreadyClosed
        if status == CrisisEscalation.Status.IN_REVIEW:
            if case.status == CrisisEscalation.Status.IN_REVIEW:
                raise InvalidTransition("Case is already in review.")
            case.status = CrisisEscalation.Status.IN_REVIEW
            case.save(update_fields=["status"])
            return case

        case.status = CrisisEscalation.Status.CLOSED
        case.closed_at = now
        case.closed_by = user
        case.resolution_note = note
        case.save(update_fields=["status", "closed_at", "closed_by", "resolution_note"])
        if case.crisis_event_id:
            PsychologyCrisisEvent.objects.filter(pk=case.crisis_event_id, acknowledged_at__isnull=True).update(
                acknowledged_at=now
            )
        others = CrisisEscalation.objects.filter(status__in=OPEN_STATUSES).exclude(pk=case.pk)
        if case.run_id and not others.filter(run_id=case.run_id).exists():
            HealthAlert.objects.filter(run_id=case.run_id, status=HealthAlert.Status.ACTIVE).update(
                status=HealthAlert.Status.RESOLVED, resolved_at=now
            )
        if not others.filter(patient_id=case.patient_id).exists():
            PsychologyProfile.objects.filter(user_id=case.patient_id).update(physician_review_required=False)
        return case
