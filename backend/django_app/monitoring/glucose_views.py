import logging
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from coordination.policy import GLUCOSE_LOW_WINDOW
from coordination.tasks import evaluate_task
from core.ai_tasks import enqueue_after_commit
from users.access import resolve_patient_scope
from users.models import UserRole

from .api_schemas import (
    GlucoseCreateSerializer,
    GlucoseImportRequestSerializer,
    GlucoseImportResultSerializer,
    GlucoseListResponseSerializer,
    GlucoseReadingSerializer,
    LabTrendsResponseSerializer,
)
from .glucose import SEVERE_LOW, daily, summarize
from .glucose_csv import CsvImportError, CsvTooLarge, parse_glucose_csv
from .labs import build_trends
from .models import GlucoseReading, PatientLabResult
from .sync import sync_profile

logger = logging.getLogger(__name__)

LIST_CAP = 500
WINDOWS = (7, 14, 30)
FUTURE_SLACK = timedelta(minutes=5)  # a phone clock a little ahead is fine, a wrong date is not

_PATIENT_ONLY = {"detail": "Only patients can change their glucose log."}
IMPORT_CONTEXT = GlucoseReading.Context.OTHER  # exports carry no meal context


def single_patient(request):
    """The one patient a read is about: (id, None), (None, None) for an empty scope, or (None, error response)."""
    ids, error = resolve_patient_scope(request.user, request.query_params.get("patient_id"))
    if error is not None:
        return None, error
    if not ids:
        return None, None
    if len(ids) > 1:
        return None, Response({"detail": "patient_id is required"}, status=status.HTTP_400_BAD_REQUEST)
    return ids[0], None


def _sync_after_fasting_change(patient_id: int, deleted_mg_dl: int | None = None) -> None:
    """The reading is already saved, so a sync error must not turn the request into a 500; log the class only."""
    try:
        sync_profile(patient_id, hba1c=False, deleted_mg_dl=deleted_mg_dl)  # the patient may have typed their own HbA1c
    except Exception as exc:
        logger.warning("glucose profile sync failed: %s", type(exc).__name__)


def _payload(row: GlucoseReading) -> dict:
    return {
        "id": row.id,
        "mg_dl": row.mg_dl,
        "measured_at": row.measured_at.isoformat(),
        "context": row.context,
        "source": row.source,
        "note": row.note,
    }


class GlucoseView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="glucose_list",
        parameters=[
            OpenApiParameter("patient_id", str, required=False),
            OpenApiParameter("days", int, required=False, enum=list(WINDOWS)),
        ],
        responses=GlucoseListResponseSerializer,
    )
    def get(self, request):
        try:
            days = int(request.query_params.get("days", 14))
        except ValueError:
            days = None
        if days not in WINDOWS:
            return Response({"detail": "days must be 7, 14 or 30"}, status=status.HTTP_400_BAD_REQUEST)
        patient_id, error = single_patient(request)
        if error is not None:
            return error

        rows = GlucoseReading.objects.none()
        if patient_id is not None:
            rows = GlucoseReading.objects.filter(
                patient_id=patient_id, measured_at__gte=timezone.now() - timedelta(days=days)
            )
        readings = list(rows.values_list("measured_at", "mg_dl"))  # every reading, not just the capped list
        return Response(
            {
                "items": [_payload(r) for r in rows[:LIST_CAP]],
                "total": len(readings),
                "summary": summarize([v for _, v in readings]),
                "daily": daily(readings),
            }
        )

    @extend_schema(request=GlucoseCreateSerializer, responses={201: GlucoseReadingSerializer})
    def post(self, request):
        if getattr(request.user, "role", None) != UserRole.PATIENT:
            return Response(_PATIENT_ONLY, status=status.HTTP_403_FORBIDDEN)
        body = GlucoseCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        measured_at = data.get("measured_at") or timezone.now()
        if measured_at > timezone.now() + FUTURE_SLACK:
            return Response({"measured_at": ["Cannot be in the future."]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            with transaction.atomic():
                row = GlucoseReading.objects.create(
                    patient=request.user,
                    mg_dl=data["mg_dl"],
                    measured_at=measured_at,
                    context=data.get("context", GlucoseReading.Context.OTHER),
                    note=data.get("note", ""),
                )
        except IntegrityError:  # the unique (patient, measured_at, mg_dl) row exists
            return Response({"detail": "This reading is already recorded."}, status=status.HTTP_409_CONFLICT)
        if row.context == GlucoseReading.Context.FASTING:
            _sync_after_fasting_change(request.user.id)
        if row.mg_dl < SEVERE_LOW and row.measured_at >= timezone.now() - GLUCOSE_LOW_WINDOW:
            enqueue_after_commit(evaluate_task, request.user.id, "event")  # the 5-minute sweep is the backstop
        return Response(_payload(row), status=status.HTTP_201_CREATED)


class GlucoseDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        if getattr(request.user, "role", None) != UserRole.PATIENT:
            return Response(_PATIENT_ONLY, status=status.HTTP_403_FORBIDDEN)
        row = get_object_or_404(GlucoseReading, pk=pk, patient=request.user)
        was_fasting = row.context == GlucoseReading.Context.FASTING
        row.delete()
        if was_fasting:
            _sync_after_fasting_change(request.user.id, deleted_mg_dl=row.mg_dl)
        return Response(status=status.HTTP_204_NO_CONTENT)


class GlucoseImportView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]

    @extend_schema(
        request={"multipart/form-data": GlucoseImportRequestSerializer},
        responses={200: GlucoseImportResultSerializer},
    )
    def post(self, request):
        if getattr(request.user, "role", None) != UserRole.PATIENT:
            return Response(_PATIENT_ONLY, status=status.HTTP_403_FORBIDDEN)
        body = GlucoseImportRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        file = body.validated_data["file"]
        if file.size > settings.UPLOAD_MAX_MB * 1024 * 1024:  # before reading the body
            return Response({"detail": CsvTooLarge.code}, status=status.HTTP_400_BAD_REQUEST)
        try:
            parsed = parse_glucose_csv(file.read(), body.validated_data.get("date_order"))
        except CsvImportError as exc:
            return Response({"detail": exc.code}, status=status.HTTP_400_BAD_REQUEST)

        batch = uuid4()
        tz = timezone.get_current_timezone()
        # zoneinfo never raises on a DST gap or fold: make_aware takes fold=0, deterministically.
        unique = dict.fromkeys((timezone.make_aware(at, tz), mg) for at, mg in parsed.rows)  # the file can repeat a row
        with transaction.atomic():
            GlucoseReading.objects.bulk_create(
                [
                    GlucoseReading(
                        patient=request.user,
                        mg_dl=mg,
                        measured_at=at,
                        context=IMPORT_CONTEXT,
                        source=GlucoseReading.Source.CSV,
                        import_batch=batch,
                    )
                    for at, mg in unique
                ],
                ignore_conflicts=True,
                batch_size=1000,
            )
            inserted = GlucoseReading.objects.filter(patient=request.user, import_batch=batch)
            imported = inserted.count()  # exactly the rows this import added, even with a concurrent writer
            has_fasting = inserted.filter(context=GlucoseReading.Context.FASTING).exists()
            recent_low = inserted.filter(
                mg_dl__lt=SEVERE_LOW, measured_at__gte=timezone.now() - GLUCOSE_LOW_WINDOW
            ).exists()
        if has_fasting:
            _sync_after_fasting_change(request.user.id)
        if recent_low:  # once per import, however many lows it holds
            enqueue_after_commit(evaluate_task, request.user.id, "event")
        return Response(
            {
                "batch": str(batch),
                "imported": imported,
                "skipped_duplicate": len(parsed.rows) - imported,
                "rejected": parsed.rejected,
                "errors": parsed.errors,
            }
        )


class GlucoseImportUndoView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={204: None})
    def delete(self, request, batch):
        if getattr(request.user, "role", None) != UserRole.PATIENT:
            return Response(_PATIENT_ONLY, status=status.HTTP_403_FORBIDDEN)
        # Another patient's batch matches nothing: still 204, so batch ids reveal nothing.
        GlucoseReading.objects.filter(patient=request.user, import_batch=batch).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class LabTrendsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="lab_trends",
        parameters=[OpenApiParameter("patient_id", str, required=False)],
        responses=LabTrendsResponseSerializer,
    )
    def get(self, request):
        patient_id, error = single_patient(request)
        if error is not None:
            return error
        labs = PatientLabResult.objects.none()
        if patient_id is not None:
            labs = PatientLabResult.objects.filter(patient_id=patient_id, numeric_value__isnull=False)
        return Response(build_trends(labs))
