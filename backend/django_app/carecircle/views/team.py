"""The patient's care team: patients list verified doctors and link to them, invite caregivers, and
remove either link; caregivers list and answer pending invitations.

Only verified doctors (DoctorProfile.is_verified) are listed or linkable. Caregiver links start pending
and grant access only once accepted. A caregiver listing a patient's doctors for booking is
checked with users.access.can_access_patient_documents, the same rule the rest of the API uses.
"""
from __future__ import annotations

from django.db import transaction
from django.utils.timezone import now
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.access import can_access_patient_documents, parse_patient_pk
from users.models import PatientCaregiverLink, PatientDoctorLink, User, UserRole

from ..models import Appointment
from ..permissions import IsCaregiver, IsPatient
from .common import _doctor_link_rows_for_patient, _user_display

# ── Available members to link ─────────────────────────────────────────────────


class AvailableDoctorsView(APIView):
    """Patient-only: list all doctors not yet linked."""
    permission_classes = [IsAuthenticated, IsPatient]

    def get(self, request):
        linked_ids = set(PatientDoctorLink.objects.filter(patient=request.user).values_list("doctor_id", flat=True))
        doctors = (
            User.objects.filter(role=UserRole.DOCTOR, doctor_profile__is_verified=True)
            .exclude(pk__in=linked_ids)
            .select_related("doctor_profile")
        )
        payload = []
        for d in doctors:
            profile = getattr(d, "doctor_profile", None)
            payload.append({
                "id": d.pk,
                "name": _user_display(d),
                "username": d.username,
                "specialization": profile.specialization if profile else "",
                "license_number": profile.license_number if profile else "",
                "hospital_affiliation": profile.hospital_affiliation if profile else "",
            })
        return Response({"items": payload, "total": len(payload)})


class AvailableCaregiversView(APIView):
    """Patient-only: list all caregivers not yet linked (any status)."""
    permission_classes = [IsAuthenticated, IsPatient]

    def get(self, request):
        linked_ids = set(PatientCaregiverLink.objects.filter(patient=request.user).values_list("caregiver_id", flat=True))
        caregivers = (
            User.objects.filter(role=UserRole.CAREGIVER)
            .exclude(pk__in=linked_ids)
            .select_related("caregiver_profile")
        )
        payload = []
        for c in caregivers:
            profile = getattr(c, "caregiver_profile", None)
            payload.append({
                "id": c.pk,
                "name": _user_display(c),
                "username": c.username,
                "relationship": profile.relationship if profile else "",
                "is_professional": profile.is_professional if profile else False,
            })
        return Response({"items": payload, "total": len(payload)})


# ── Patient: manage doctor links ──────────────────────────────────────────────


class MyDoctorView(APIView):
    """Patient-only: list and create doctor links."""
    permission_classes = [IsAuthenticated, IsPatient]

    def get(self, request):
        payload = _doctor_link_rows_for_patient(request.user)
        return Response({"items": payload, "total": len(payload)})

    def post(self, request):
        doctor_id = request.data.get("doctor_id")
        if not doctor_id:
            return Response({"detail": "doctor_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            doctor = User.objects.get(pk=doctor_id, role=UserRole.DOCTOR, doctor_profile__is_verified=True)
        except User.DoesNotExist:
            return Response({"detail": "Doctor not found."}, status=status.HTTP_404_NOT_FOUND)

        link, created = PatientDoctorLink.objects.get_or_create(patient=request.user, doctor=doctor)
        if not created:
            return Response({"detail": "Already linked to this doctor."}, status=status.HTTP_409_CONFLICT)

        profile = getattr(doctor, "doctor_profile", None)
        return Response(
            {
                "id": link.pk,
                "doctor_id": doctor.pk,
                "name": _user_display(doctor),
                "specialization": profile.specialization if profile else "",
                "hospital_affiliation": profile.hospital_affiliation if profile else "",
                "linked_at": link.linked_at.isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )


class MyDoctorDetailView(APIView):
    """Patient-only: remove a doctor link."""
    permission_classes = [IsAuthenticated, IsPatient]

    def delete(self, request, pk):
        try:
            link = PatientDoctorLink.objects.get(pk=pk, patient=request.user)
        except PatientDoctorLink.DoesNotExist:
            return Response({"detail": "Link not found."}, status=status.HTTP_404_NOT_FOUND)

        moment = now()
        with transaction.atomic():
            link.delete()
            Appointment.objects.filter(
                patient=request.user, doctor_id=link.doctor_id, status=Appointment.Status.SCHEDULED, starts_at__gt=moment,
            ).update(status=Appointment.Status.CANCELLED, cancelled_by=request.user, cancelled_at=moment)
        return Response(status=status.HTTP_204_NO_CONTENT)


class BookingDoctorsForPatientView(APIView):
    """Patient or caregiver: list a patient's linked doctors (for booking flows)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        role = getattr(request.user, "role", None)
        raw_pid = request.query_params.get("patient_id")

        if role == UserRole.PATIENT:
            patient = request.user
            if raw_pid is not None and raw_pid != "":
                pid = parse_patient_pk(raw_pid)
                if pid is None or pid != int(patient.pk):
                    return Response({"detail": "Invalid patient context."}, status=status.HTTP_403_FORBIDDEN)
        elif role == UserRole.CAREGIVER:
            pid = parse_patient_pk(raw_pid or "")
            if pid is None:
                return Response({"detail": "patient_id is required."}, status=status.HTTP_400_BAD_REQUEST)
            if not can_access_patient_documents(request.user, pid):
                return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
            patient = User.objects.filter(pk=pid, role=UserRole.PATIENT).first()
            if patient is None:
                return Response({"detail": "Patient not found."}, status=status.HTTP_404_NOT_FOUND)
        else:
            return Response({"detail": "Only patients and caregivers may use this endpoint."}, status=status.HTTP_403_FORBIDDEN)

        payload = _doctor_link_rows_for_patient(patient)
        return Response({"items": payload, "total": len(payload)})


# ── Patient: manage caregiver invitations ─────────────────────────────────────


class MyCaregiverView(APIView):
    """Patient-only: list caregiver links (all statuses) and send new invitations."""
    permission_classes = [IsAuthenticated, IsPatient]

    def get(self, request):
        links = PatientCaregiverLink.objects.filter(patient=request.user).select_related("caregiver__caregiver_profile")
        payload = []
        for link in links:
            c = link.caregiver
            profile = getattr(c, "caregiver_profile", None)
            payload.append({
                "id": link.pk,
                "caregiver_id": c.pk,
                "name": _user_display(c),
                "username": c.username,
                "relationship": profile.relationship if profile else "",
                "is_professional": profile.is_professional if profile else False,
                "status": link.status,
                "created_at": link.created_at.isoformat(),
                "responded_at": link.responded_at.isoformat() if link.responded_at else None,
            })
        return Response({"items": payload, "total": len(payload)})

    def post(self, request):
        caregiver_id = request.data.get("caregiver_id")
        if not caregiver_id:
            return Response({"detail": "caregiver_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            caregiver = User.objects.get(pk=caregiver_id, role=UserRole.CAREGIVER)
        except User.DoesNotExist:
            return Response({"detail": "Caregiver not found."}, status=status.HTTP_404_NOT_FOUND)

        if PatientCaregiverLink.objects.filter(patient=request.user, caregiver=caregiver).exists():
            return Response({"detail": "Invitation already sent or link already exists."}, status=status.HTTP_409_CONFLICT)

        link = PatientCaregiverLink.objects.create(
            patient=request.user,
            caregiver=caregiver,
            status="pending",
        )
        profile = getattr(caregiver, "caregiver_profile", None)
        return Response(
            {
                "id": link.pk,
                "caregiver_id": caregiver.pk,
                "name": _user_display(caregiver),
                "relationship": profile.relationship if profile else "",
                "is_professional": profile.is_professional if profile else False,
                "status": link.status,
                "created_at": link.created_at.isoformat(),
                "responded_at": None,
            },
            status=status.HTTP_201_CREATED,
        )


class MyCaregiverDetailView(APIView):
    """Patient-only: cancel / remove a caregiver link."""
    permission_classes = [IsAuthenticated, IsPatient]

    def delete(self, request, pk):
        try:
            link = PatientCaregiverLink.objects.get(pk=pk, patient=request.user)
        except PatientCaregiverLink.DoesNotExist:
            return Response({"detail": "Link not found."}, status=status.HTTP_404_NOT_FOUND)

        link.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ── Caregiver: invitation inbox ───────────────────────────────────────────────


class PendingInvitationsView(APIView):
    """Caregiver-only: list all pending invitations received."""
    permission_classes = [IsAuthenticated, IsCaregiver]

    def get(self, request):
        links = (
            PatientCaregiverLink.objects.filter(caregiver=request.user, status="pending")
            .select_related("patient")
            .order_by("-created_at")
        )
        payload = [
            {
                "id": link.pk,
                "patient_id": link.patient.pk,
                "name": _user_display(link.patient),
                "username": link.patient.username,
                "created_at": link.created_at.isoformat(),
            }
            for link in links
        ]
        return Response({"items": payload, "total": len(payload)})


class RespondInvitationView(APIView):
    """Caregiver-only: accept or reject a specific pending invitation."""
    permission_classes = [IsAuthenticated, IsCaregiver]

    def post(self, request, pk):
        try:
            link = PatientCaregiverLink.objects.get(pk=pk, caregiver=request.user, status="pending")
        except PatientCaregiverLink.DoesNotExist:
            return Response({"detail": "Pending invitation not found."}, status=status.HTTP_404_NOT_FOUND)

        action = (request.data.get("action") or "").strip().lower()
        if action not in ("accept", "reject"):
            return Response({"detail": "action must be 'accept' or 'reject'."}, status=status.HTTP_400_BAD_REQUEST)

        link.status = "accepted" if action == "accept" else "rejected"
        link.responded_at = now()
        link.save(update_fields=["status", "responded_at"])

        return Response({
            "id": link.pk,
            "status": link.status,
            "responded_at": link.responded_at.isoformat(),
        })
