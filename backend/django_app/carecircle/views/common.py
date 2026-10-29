from __future__ import annotations

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.response import Response

from users.access import can_access_patient_documents, parse_patient_pk
from users.models import PatientDoctorLink, User, UserRole

from ..models import Appointment, FamilyUpdate


def _user_display(u: User | None) -> str:
    if u is None:
        return "Unknown"
    full = f"{u.first_name} {u.last_name}".strip()
    return full or u.username


def _parse_iso_datetime(raw, field_label: str) -> tuple:
    """Return (datetime | None, error Response | None)."""
    if raw is None or raw == "":
        return None, Response({"detail": f"{field_label} is required."}, status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(raw, str):
        return None, Response({"detail": f"{field_label} must be a string."}, status=status.HTTP_400_BAD_REQUEST)
    dt = parse_datetime(raw.replace("Z", "+00:00"))
    if dt is None:
        return None, Response({"detail": f"Invalid ISO datetime for {field_label}."}, status=status.HTTP_400_BAD_REQUEST)
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt, None


def _appointment_api_dict(appt: Appointment) -> dict:
    return {
        "id": appt.id,
        "patient_id": int(appt.patient_id),
        "patient_name": _user_display(appt.patient),
        "doctor_name": _user_display(appt.doctor),
        "caregiver_name": _user_display(appt.caregiver),
        "title": appt.title,
        "starts_at": appt.starts_at.isoformat(),
        "ends_at": appt.ends_at.isoformat(),
        "status": appt.status,
        "reminder_sent": appt.reminder_sent,
        "cancelled_at": appt.cancelled_at.isoformat() if appt.cancelled_at else None,
        "cancelled_by_name": _user_display(appt.cancelled_by) if appt.cancelled_by_id else None,
    }


def _update_api_dict(update: FamilyUpdate) -> dict:
    return {
        "id": update.id,
        "patient_id": int(update.patient_id),
        "patient_name": _user_display(update.patient),
        "from_name": (
            "Care agent"
            if update.source == FamilyUpdate.Source.AGENT
            else (_user_display(update.caregiver) if update.caregiver else "System")
        ),
        "summary": update.summary,
        "created_at": update.created_at.isoformat(),
        "source": update.source,
    }


def _doctor_link_rows_for_patient(patient: User) -> list[dict]:
    rows: list[dict] = []
    links = PatientDoctorLink.objects.filter(patient=patient).select_related("doctor__doctor_profile")
    for link in links:
        d = link.doctor
        profile = getattr(d, "doctor_profile", None)
        rows.append({
            "id": link.pk,
            "doctor_id": d.pk,
            "name": _user_display(d),
            "username": d.username,
            "specialization": profile.specialization if profile else "",
            "hospital_affiliation": profile.hospital_affiliation if profile else "",
            "linked_at": link.linked_at.isoformat(),
        })
    return rows


def _coerce_optional_patient_id_raw(raw) -> str | None:
    if raw is None or raw == "":
        return None
    return str(raw).strip() or None


def _resolve_booking_target_patient(request, raw_patient_id: str | None) -> tuple[User | None, Response | None]:
    """Which patient the appointment is for (patient self-booking or caregiver acting for a linked patient)."""
    role = getattr(request.user, "role", None)
    if role == UserRole.PATIENT:
        if raw_patient_id is not None:
            pid = parse_patient_pk(raw_patient_id)
            if pid is None or pid != int(request.user.pk):
                return None, Response({"detail": "Patients may only book for themselves."}, status=status.HTTP_403_FORBIDDEN)
        return request.user, None

    if role == UserRole.CAREGIVER:
        if raw_patient_id is None:
            return None, Response({"detail": "patient_id is required for caregivers."}, status=status.HTTP_400_BAD_REQUEST)
        pid = parse_patient_pk(raw_patient_id)
        if pid is None:
            return None, Response({"detail": "patient_id must be a positive integer."}, status=status.HTTP_400_BAD_REQUEST)
        if not can_access_patient_documents(request.user, pid):
            return None, Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        patient = User.objects.filter(pk=pid, role=UserRole.PATIENT).first()
        if patient is None:
            return None, Response({"detail": "Patient not found."}, status=status.HTTP_404_NOT_FOUND)
        return patient, None

    return None, Response({"detail": "Only patients and caregivers may book appointments."}, status=status.HTTP_403_FORBIDDEN)
