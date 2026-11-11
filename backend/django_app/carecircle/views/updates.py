from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.ai_tasks import enqueue_after_commit
from notifications.tasks import send_pending
from users.access import can_access_patient_documents
from users.access import resolve_patient_scope as _resolve_patient_scope
from users.models import UserRole

from .. import notify
from ..api_schemas import FamilyUpdateCreateSerializer, FamilyUpdateSerializer
from ..models import Appointment, FamilyUpdate
from .common import _appointment_api_dict, _update_api_dict


class CareCircleUpdatesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if getattr(request.user, "role", None) == UserRole.DOCTOR:
            return Response({"detail": "Care Circle is only available to patients and caregivers."}, status=status.HTTP_403_FORBIDDEN)
        patient_ids, error = _resolve_patient_scope(request.user, request.query_params.get("patient_id"))
        if error is not None:
            return error
        if not patient_ids:
            return Response({"items": [], "total": 0})

        updates_qs = FamilyUpdate.objects.filter(patient_id__in=patient_ids).select_related("patient", "caregiver")
        viewer_role = getattr(request.user, "role", None)
        if viewer_role == UserRole.PATIENT:
            updates_qs = updates_qs.filter(
                Q(source=FamilyUpdate.Source.HUMAN)
                | (Q(source=FamilyUpdate.Source.AGENT) & Q(caregiver_id__isnull=True))
            )
        elif viewer_role == UserRole.CAREGIVER:
            updates_qs = updates_qs.filter(
                Q(source=FamilyUpdate.Source.HUMAN)
                | (Q(source=FamilyUpdate.Source.AGENT) & Q(caregiver_id=request.user.pk))
            )
        updates = updates_qs.order_by("-created_at")[:100]
        payload = [_update_api_dict(update) for update in updates]
        return Response({"items": payload, "total": len(payload)})

    @extend_schema(request=FamilyUpdateCreateSerializer, responses={201: FamilyUpdateSerializer})
    def post(self, request):
        if getattr(request.user, "role", None) != UserRole.CAREGIVER:
            return Response({"detail": "Only caregivers can post updates."}, status=status.HTTP_403_FORBIDDEN)
        ser = FamilyUpdateCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        patient_id = ser.validated_data["patient_id"]
        if not can_access_patient_documents(request.user, patient_id):
            return Response({"detail": "You are not linked to this patient."}, status=status.HTTP_403_FORBIDDEN)
        with transaction.atomic():
            update = FamilyUpdate.objects.create(
                patient_id=patient_id, caregiver=request.user, summary=ser.validated_data["summary"],
            )
            notify.update_posted(update)
            enqueue_after_commit(send_pending)
        return Response(_update_api_dict(update), status=status.HTTP_201_CREATED)


class CareCircleAppointmentsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if getattr(request.user, "role", None) == UserRole.DOCTOR:
            return Response({"detail": "Care Circle is only available to patients and caregivers."}, status=status.HTTP_403_FORBIDDEN)
        patient_ids, error = _resolve_patient_scope(request.user, request.query_params.get("patient_id"))
        if error is not None:
            return error
        if not patient_ids:
            return Response({"items": [], "total": 0})

        appointments = (
            Appointment.objects.filter(patient_id__in=patient_ids)
            .select_related("patient", "doctor", "caregiver", "cancelled_by")
            .order_by("-starts_at")[:100]
        )
        payload = [_appointment_api_dict(appt) for appt in appointments]
        return Response({"items": payload, "total": len(payload)})
