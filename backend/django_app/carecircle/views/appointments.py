"""Explicit appointment slots: doctors publish, list, delete and bulk-create slots (overlaps are
rejected, or skipped in bulk). Patients, or caregivers with access to the patient, list bookable slots of a
linked doctor, book and cancel; doctors cannot book or cancel.

Booking locks the slot row (select_for_update inside a transaction) and booking_slot is one-to-one, so a
slot cannot be booked twice. Deleting a slot that already has a booking is refused (a check without a lock).
"""
from __future__ import annotations

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.access import can_access_patient_documents
from users.models import PatientDoctorLink, UserRole

from ..models import Appointment, AppointmentSlot
from ..permissions import IsDoctor
from .common import (
    _appointment_api_dict,
    _coerce_optional_patient_id_raw,
    _parse_iso_datetime,
    _resolve_booking_target_patient,
)


def _doctor_slot_overlaps(doctor_id: int, starts_at, ends_at, exclude_pk: int | None = None) -> bool:
    q = AppointmentSlot.objects.filter(
        doctor_id=doctor_id,
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    )
    if exclude_pk is not None:
        q = q.exclude(pk=exclude_pk)
    return q.exists()


# ── Doctor: appointment slots ─────────────────────────────────────────────────


class MyAppointmentSlotsView(APIView):
    """Doctor-only: list and create availability slots."""

    permission_classes = [IsAuthenticated, IsDoctor]

    def get(self, request):
        slots_qs = (
            AppointmentSlot.objects.filter(doctor=request.user)
            .annotate(is_booked=Exists(Appointment.objects.filter(booking_slot_id=OuterRef("pk"))))
            .order_by("starts_at")
        )
        payload = [
            {
                "id": slot.id,
                "doctor_id": int(slot.doctor_id),
                "starts_at": slot.starts_at.isoformat(),
                "ends_at": slot.ends_at.isoformat(),
                "is_booked": slot.is_booked,
                "created_at": slot.created_at.isoformat(),
            }
            for slot in slots_qs
        ]
        return Response({"items": payload, "total": len(payload)})

    def post(self, request):
        starts_raw = request.data.get("starts_at")
        ends_raw = request.data.get("ends_at")
        starts_at, e1 = _parse_iso_datetime(starts_raw, "starts_at")
        if e1 is not None:
            return e1
        ends_at, e2 = _parse_iso_datetime(ends_raw, "ends_at")
        if e2 is not None:
            return e2
        if starts_at is None or ends_at is None:
            return Response({"detail": "Invalid datetime values."}, status=status.HTTP_400_BAD_REQUEST)
        if ends_at <= starts_at:
            return Response({"detail": "ends_at must be after starts_at."}, status=status.HTTP_400_BAD_REQUEST)

        if _doctor_slot_overlaps(int(request.user.pk), starts_at, ends_at):
            return Response({"detail": "Overlaps another slot you already published."}, status=status.HTTP_409_CONFLICT)

        slot = AppointmentSlot.objects.create(doctor=request.user, starts_at=starts_at, ends_at=ends_at)
        return Response(
            {
                "id": slot.id,
                "doctor_id": int(slot.doctor_id),
                "starts_at": slot.starts_at.isoformat(),
                "ends_at": slot.ends_at.isoformat(),
                "is_booked": False,
                "created_at": slot.created_at.isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )


class MyAppointmentSlotDetailView(APIView):
    """Doctor-only: delete an unbooked slot."""

    permission_classes = [IsAuthenticated, IsDoctor]

    def delete(self, request, pk):
        try:
            slot = AppointmentSlot.objects.get(pk=pk, doctor=request.user)
        except AppointmentSlot.DoesNotExist:
            return Response({"detail": "Slot not found."}, status=status.HTTP_404_NOT_FOUND)

        if Appointment.objects.filter(booking_slot=slot).exists():
            return Response({"detail": "Cannot delete a slot that already has a booking."}, status=status.HTTP_409_CONFLICT)

        slot.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BookableSlotsView(APIView):
    """Patient or caregiver: list upcoming unbooked slots for a doctor linked to the booking patient."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        raw_doctor_id = request.query_params.get("doctor_id")
        if raw_doctor_id is None:
            return Response({"detail": "doctor_id query parameter is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            doctor_id = int(raw_doctor_id)
        except (TypeError, ValueError):
            return Response({"detail": "doctor_id must be an integer."}, status=status.HTTP_400_BAD_REQUEST)

        booking_patient, perr = _resolve_booking_target_patient(request, _coerce_optional_patient_id_raw(request.query_params.get("patient_id")))
        if perr is not None:
            return perr
        if booking_patient is None:
            return Response({"detail": "Booking patient could not be resolved."}, status=status.HTTP_400_BAD_REQUEST)

        linked = PatientDoctorLink.objects.filter(patient=booking_patient, doctor_id=doctor_id).exists()
        if not linked:
            return Response({"detail": "That patient is not linked to this doctor."}, status=status.HTTP_403_FORBIDDEN)

        t = timezone.now()
        slots = (
            AppointmentSlot.objects.filter(
                doctor_id=doctor_id,
                starts_at__gte=t,
            )
            .annotate(is_booked=Exists(Appointment.objects.filter(booking_slot_id=OuterRef("pk"))))
            .filter(is_booked=False)
            .order_by("starts_at")
        )
        payload = [
            {
                "id": slot.id,
                "doctor_id": int(slot.doctor_id),
                "starts_at": slot.starts_at.isoformat(),
                "ends_at": slot.ends_at.isoformat(),
            }
            for slot in slots
        ]
        return Response({"items": payload, "total": len(payload)})


class BookAppointmentView(APIView):
    """Patient or caregiver: book an open slot for a patient (creates Appointment)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        slot_id = request.data.get("slot_id")
        if slot_id is None:
            return Response({"detail": "slot_id is required."}, status=status.HTTP_400_BAD_REQUEST)
        title = (request.data.get("title") or "").strip() or "Consultation"

        try:
            slot_pk = int(slot_id)
        except (TypeError, ValueError):
            return Response({"detail": "slot_id must be an integer."}, status=status.HTTP_400_BAD_REQUEST)

        booking_patient, perr = _resolve_booking_target_patient(request, _coerce_optional_patient_id_raw(request.data.get("patient_id")))
        if perr is not None:
            return perr
        if booking_patient is None:
            return Response({"detail": "Booking patient could not be resolved."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            try:
                slot = AppointmentSlot.objects.select_for_update().select_related("doctor").get(pk=slot_pk)
            except AppointmentSlot.DoesNotExist:
                return Response({"detail": "Slot not found."}, status=status.HTTP_404_NOT_FOUND)

            if not PatientDoctorLink.objects.filter(patient=booking_patient, doctor_id=slot.doctor_id).exists():
                return Response({"detail": "That patient is not linked to this doctor."}, status=status.HTTP_403_FORBIDDEN)

            if slot.starts_at < timezone.now():
                return Response({"detail": "That slot has already passed."}, status=status.HTTP_409_CONFLICT)

            if Appointment.objects.filter(booking_slot=slot).exists():
                return Response({"detail": "That slot was just booked."}, status=status.HTTP_409_CONFLICT)

            appt = Appointment.objects.create(
                patient=booking_patient,
                doctor=slot.doctor,
                title=title[:255],
                starts_at=slot.starts_at,
                ends_at=slot.ends_at,
                booking_slot=slot,
                status=Appointment.Status.SCHEDULED,
            )

        appt_full = Appointment.objects.select_related("patient", "doctor", "caregiver").get(pk=appt.pk)
        return Response(_appointment_api_dict(appt_full), status=status.HTTP_201_CREATED)


class CancelAppointmentView(APIView):
    """Patient or caregiver: cancel a scheduled appointment and free the booking slot."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        role = getattr(request.user, "role", None)
        if role not in (UserRole.PATIENT, UserRole.CAREGIVER):
            return Response({"detail": "Only patients and caregivers may cancel visits."}, status=status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            try:
                appt = Appointment.objects.select_for_update().get(pk=pk)
            except Appointment.DoesNotExist:
                return Response({"detail": "Appointment not found."}, status=status.HTTP_404_NOT_FOUND)

            if role == UserRole.PATIENT:
                if appt.patient_id != request.user.pk:
                    return Response({"detail": "Appointment not found."}, status=status.HTTP_404_NOT_FOUND)
            elif not can_access_patient_documents(request.user, int(appt.patient_id)):
                return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)

            if appt.status != Appointment.Status.SCHEDULED:
                return Response({"detail": "Only scheduled appointments can be cancelled."}, status=status.HTTP_400_BAD_REQUEST)

            appt.status = Appointment.Status.CANCELLED
            appt.booking_slot = None
            appt.save(update_fields=["status", "booking_slot"])

        appt_refresh = Appointment.objects.select_related("patient", "doctor", "caregiver").get(pk=appt.pk)
        return Response(_appointment_api_dict(appt_refresh))


# ── Doctor: bulk slot creation ────────────────────────────────────────────────


class MyAppointmentSlotsBulkView(APIView):
    """Doctor-only: create many slots in one request; overlapping ones are silently skipped."""

    permission_classes = [IsAuthenticated, IsDoctor]

    def post(self, request):
        raw_slots = request.data.get("slots")
        if not isinstance(raw_slots, list):
            return Response({"detail": "slots must be an array."}, status=status.HTTP_400_BAD_REQUEST)
        if len(raw_slots) == 0:
            return Response({"detail": "slots must not be empty."}, status=status.HTTP_400_BAD_REQUEST)
        if len(raw_slots) > 500:
            return Response({"detail": "Cannot create more than 500 slots at once."}, status=status.HTTP_400_BAD_REQUEST)

        parsed: list[tuple] = []
        for i, item in enumerate(raw_slots):
            if not isinstance(item, dict):
                return Response({"detail": f"slots[{i}] must be an object."}, status=status.HTTP_400_BAD_REQUEST)
            starts_at, e1 = _parse_iso_datetime(item.get("starts_at"), f"slots[{i}].starts_at")
            if e1 is not None:
                return e1
            ends_at, e2 = _parse_iso_datetime(item.get("ends_at"), f"slots[{i}].ends_at")
            if e2 is not None:
                return e2
            if ends_at <= starts_at:
                return Response(
                    {"detail": f"slots[{i}]: ends_at must be after starts_at."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            parsed.append((starts_at, ends_at))

        created_items = []
        skipped = 0

        with transaction.atomic():
            for starts_at, ends_at in parsed:
                if _doctor_slot_overlaps(int(request.user.pk), starts_at, ends_at):
                    skipped += 1
                    continue
                slot = AppointmentSlot.objects.create(
                    doctor=request.user,
                    starts_at=starts_at,
                    ends_at=ends_at,
                )
                created_items.append({
                    "id": slot.id,
                    "doctor_id": int(slot.doctor_id),
                    "starts_at": slot.starts_at.isoformat(),
                    "ends_at": slot.ends_at.isoformat(),
                    "is_booked": False,
                    "created_at": slot.created_at.isoformat(),
                })

        return Response(
            {"created": len(created_items), "skipped": skipped, "items": created_items},
            status=status.HTTP_201_CREATED,
        )
