from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.access import can_access_patient_documents

from .api_schemas import ClinicalCaseListSerializer, ClinicalCaseSerializer, ClinicalCaseUpdateSerializer
from .cases import OPEN_STATUSES, AlreadyClosed, InvalidTransition, case_payload, update_case
from .models import CrisisEscalation
from .views_clinical_support import _assigned_patient_ids


def _not_a_doctor(user) -> Response | None:
    if getattr(user, "role", None) != "doctor":
        return Response({"detail": "Only doctors can manage cases."}, status=status.HTTP_403_FORBIDDEN)
    return None


class ClinicalCaseListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=ClinicalCaseListSerializer)
    def get(self, request):
        if (denied := _not_a_doctor(request.user)) is not None:
            return denied
        rows = (
            CrisisEscalation.objects.filter(patient_id__in=_assigned_patient_ids(request.user), status__in=OPEN_STATUSES)
            .select_related("patient", "physician")
            .order_by("-created_at")[:100]
        )
        items = [case_payload(c) for c in rows]
        return Response({"items": items, "total": len(items)})


class ClinicalCaseDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=ClinicalCaseUpdateSerializer, responses=ClinicalCaseSerializer)
    def patch(self, request, pk: int):
        if (denied := _not_a_doctor(request.user)) is not None:
            return denied
        case = get_object_or_404(CrisisEscalation, pk=pk)
        if not can_access_patient_documents(request.user, case.patient_id):
            return Response({"detail": "No access to this patient."}, status=status.HTTP_403_FORBIDDEN)
        serializer = ClinicalCaseUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            case = update_case(
                pk, request.user, serializer.validated_data["status"], serializer.validated_data.get("note", "")
            )
        except CrisisEscalation.DoesNotExist:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        except AlreadyClosed:
            return Response({"detail": "Case is already closed."}, status=status.HTTP_409_CONFLICT)
        except InvalidTransition as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(case_payload(case))
