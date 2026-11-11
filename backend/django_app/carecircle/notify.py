"""Who hears about a care circle event by email: everyone involved except the person who acted."""
from __future__ import annotations

from notifications.outbox import queue_event
from users.models import LinkStatus, PatientCaregiverLink

from .models import FamilyUpdate

LINKS = {"doctor": "dashboard/appointments", "patient": "dashboard/care-circle", "caregiver": "dashboard/care-circle"}


def _involved(patient, *, doctor=None, actor) -> list:
    people = [("patient", patient)]
    if doctor is not None:
        people.append(("doctor", doctor))
    links = PatientCaregiverLink.objects.filter(patient=patient, status=LinkStatus.ACCEPTED).select_related("caregiver")
    people += [("caregiver", link.caregiver) for link in links]
    seen, out = {getattr(actor, "pk", None)}, []
    for audience, user in people:
        if user.pk not in seen:
            seen.add(user.pk)
            out.append((audience, user))
    return out


def _visit(appt, actor, kind: str, title_key: str) -> int:
    return queue_event(
        event_key=f"appt:{appt.pk}:{kind}", title_key=title_key,
        recipients=_involved(appt.patient, doctor=appt.doctor, actor=actor), link_paths=LINKS,
    )


def visit_booked(appt, actor) -> int:
    return _visit(appt, actor, "booked", "visit_booked")


def visit_cancelled(appt, actor) -> int:
    return _visit(appt, actor, "cancelled", "visit_cancelled")


def update_posted(update) -> int:
    if update.source == FamilyUpdate.Source.AGENT:
        return 0
    return queue_event(
        event_key=f"update:{update.pk}", title_key="family_update",
        recipients=_involved(update.patient, actor=update.caregiver), link_paths=LINKS,
    )
