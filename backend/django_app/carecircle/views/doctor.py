"""Doctor view of their own visits: list recent and upcoming, record an outcome."""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEvent
from audit.recording import record_access, record_scope_access
from core.ai_tasks import enqueue_after_commit
from notifications.tasks import send_pending

from .. import notify
from ..api_schemas import AppointmentListSerializer, AppointmentSerializer, DoctorAppointmentUpdateSerializer
from ..models import Appointment
from ..permissions import IsDoctor
from .common import _appointment_api_dict

_RELATED = ("patient", "doctor", "caregiver", "cancelled_by")


class DoctorAppointmentListView(APIView):
    """Visits booked with this doctor from 30 days ago onwards, oldest first, at most 200."""

    permission_classes = [IsAuthenticated, IsDoctor]

    @extend_schema(responses=AppointmentListSerializer)
    def get(self, request):
        rows = list(
            Appointment.objects.filter(doctor=request.user, starts_at__gte=timezone.now() - timedelta(days=30))
            .select_related(*_RELATED)
            .order_by("starts_at")[:200]
        )
        record_scope_access(request.user, sorted({a.patient_id for a in rows}))
        return Response({"items": [_appointment_api_dict(a) for a in rows], "total": len(rows)})


class DoctorAppointmentDetailView(APIView):
    permission_classes = [IsAuthenticated, IsDoctor]

    @extend_schema(request=DoctorAppointmentUpdateSerializer, responses=AppointmentSerializer)
    def patch(self, request, pk: int):
        serializer = DoctorAppointmentUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        outcome = serializer.validated_data["status"]
        with transaction.atomic():
            appt = Appointment.objects.select_for_update().filter(pk=pk, doctor=request.user).first()
            if appt is None:
                return Response({"detail": "Appointment not found."}, status=status.HTTP_404_NOT_FOUND)
            now = timezone.now()
            started = appt.starts_at <= now
            if appt.status != Appointment.Status.SCHEDULED:
                return _conflict("Only scheduled appointments can be changed.")
            if outcome == "cancelled" and started:
                return _conflict("A visit that has started cannot be cancelled.")
            if outcome != "cancelled" and not started:
                return _conflict("The visit has not started yet.")
            appt.status = outcome
            update_fields = ["status"]
            if outcome == "cancelled":
                appt.cancelled_by = request.user
                appt.cancelled_at = now
                update_fields += ["cancelled_by", "cancelled_at"]
            appt.save(update_fields=update_fields)
            if outcome == "cancelled":
                notify.visit_cancelled(appt, request.user)
                enqueue_after_commit(send_pending)
        record_access(request.user, appt.patient_id, AuditEvent.Outcome.ALLOWED.value)
        fresh = Appointment.objects.select_related(*_RELATED).get(pk=appt.pk)
        return Response(_appointment_api_dict(fresh))


def _conflict(detail: str) -> Response:
    return Response({"detail": detail}, status=status.HTTP_409_CONFLICT)
