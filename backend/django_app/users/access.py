from __future__ import annotations

from django.contrib.auth import get_user_model

from rest_framework import status
from rest_framework.response import Response

from audit.recording import record_access, record_scope_access
from users.doctor_scope import is_verified_doctor, patient_ids_for_doctor
from users.models import PatientCaregiverLink, PatientDoctorLink

User = get_user_model()


def can_access_patient_documents(actor: User, patient_pk: int) -> bool:
    """Whether actor may list/upload/download documents for the given patient user id."""
    allowed = _can_access(actor, patient_pk)
    if not allowed or actor.pk != patient_pk:  # a patient's own access is not logged
        record_access(actor, patient_pk, "allowed" if allowed else "denied")
    return allowed


def _can_access(actor: User, patient_pk: int) -> bool:
    role = getattr(actor, "role", None)
    if role == "patient":
        return actor.pk == patient_pk
    if role == "doctor":
        return (
            is_verified_doctor(actor)
            and PatientDoctorLink.objects.filter(doctor=actor, patient_id=patient_pk).exists()
        )
    if role == "caregiver":
        return PatientCaregiverLink.objects.filter(
            caregiver=actor, patient_id=patient_pk, status="accepted"
        ).exists()
    return False


def parse_patient_pk(raw_patient_pk: object) -> int | None:
    try:
        patient_pk = int(raw_patient_pk)
    except (TypeError, ValueError):
        return None
    return patient_pk if patient_pk > 0 else None


def patient_exists(patient_pk: int) -> bool:
    return User.objects.filter(pk=patient_pk).exists()


def parse_int(raw: object, default: int) -> int:
    """Query and body numbers come from the client; garbage means the default, not a 500."""
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def resolve_patient_scope(user: User, raw_patient_id: str | None) -> tuple[list[int] | None, Response | None]:
    """Patient ids the user may read: the one asked for (if allowed), else everyone in their scope."""
    if raw_patient_id:
        patient_id = parse_patient_pk(raw_patient_id)
        if patient_id is None:
            return None, Response({"detail": "patient_id must be a positive integer"}, status=status.HTTP_400_BAD_REQUEST)
        if not can_access_patient_documents(user, patient_id):
            return None, Response({"detail": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)
        return [patient_id], None

    role = getattr(user, "role", None)
    if role == "patient":
        return [int(user.pk)], None
    if role == "doctor":
        ids = patient_ids_for_doctor(user)
        record_scope_access(user, ids)
        return ids, None
    if role == "caregiver":
        ids = list(
            PatientCaregiverLink.objects.filter(caregiver=user, status="accepted")
            .values_list("patient_id", flat=True)
            .distinct()
        )
        record_scope_access(user, ids)
        return ids, None
    return [], None
