"""Cancel a scheduled appointment: patients, or caregivers with access to the patient; doctors cannot."""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.ai_tasks import enqueue_after_commit
from notifications.tasks import send_pending
from users.access import can_access_patient_documents
from users.models import UserRole

from .. import notify
from ..models import Appointment
from .common import _appointment_api_dict


class CancelAppointmentView(APIView):
    """Patient or caregiver: cancel a scheduled appointment."""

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
            appt.cancelled_by = request.user
            appt.cancelled_at = timezone.now()
            appt.save(update_fields=["status", "cancelled_by", "cancelled_at"])
            notify.visit_cancelled(appt, request.user)
            enqueue_after_commit(send_pending)

        appt_refresh = Appointment.objects.select_related("patient", "doctor", "caregiver", "cancelled_by").get(pk=appt.pk)
        return Response(_appointment_api_dict(appt_refresh))
