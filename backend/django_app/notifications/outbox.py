"""Write the email outbox rows for one coordination message batch."""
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
