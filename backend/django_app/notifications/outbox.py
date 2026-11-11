"""Write email outbox rows: coordination message batches and care circle events."""
from __future__ import annotations

from notifications.models import EmailNotification
from users.models import PatientDoctorLink


def queue(run, patient, *, title_key: str, audiences: set[str], caregivers: list, case: bool) -> int:
    people = []
    if "patient" in audiences:
        people.append(("patient", patient))
    if "doctor" in audiences:
        people += [("doctor", l.doctor) for l in PatientDoctorLink.objects.filter(patient=patient).select_related("doctor")]
    if "caregiver" in audiences:
        people += [("caregiver", c) for c in caregivers]
    rows = []
    for audience, user in people:
        required = audience == "doctor" and case
        if user.email and (user.email_notifications or required):
            rows.append(EmailNotification(
                recipient=user, audience=audience, title_key=title_key,
                language=user.preferred_language, required=required, run=run,
            ))
    return len(EmailNotification.objects.bulk_create(rows, ignore_conflicts=True))


def queue_event(*, event_key: str, title_key: str, recipients: list, link_paths: dict | None = None) -> int:
    """One optional row per (audience, user) with an address and email on; a repeated event_key adds nothing."""
    link_paths = link_paths or {}
    rows = [
        EmailNotification(
            recipient=user, audience=audience, title_key=title_key, language=user.preferred_language,
            event_key=event_key, link_path=link_paths.get(audience, ""),
        )
        for audience, user in recipients
        if user.email and user.email_notifications
    ]
    # ignore_conflicts returns every object it was given, so count the rows instead.
    existing = EmailNotification.objects.filter(event_key=event_key).count()
    EmailNotification.objects.bulk_create(rows, ignore_conflicts=True)
    return EmailNotification.objects.filter(event_key=event_key).count() - existing
