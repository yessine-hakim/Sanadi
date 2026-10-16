from django.contrib.auth import get_user_model
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.access import parse_int

from .api_schemas import AccessEventListSerializer
from .labels import resource_label
from .models import AuditEvent

User = get_user_model()
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50
MAX_PAGE = 10**6  # keeps OFFSET inside the database integer range


class AuditAccessView(APIView):
    """Who accessed the calling patient's data. Reads the patient's own log, so it writes no audit event."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[OpenApiParameter("page", int), OpenApiParameter("page_size", int)],
        responses=AccessEventListSerializer,
    )
    def get(self, request):
        if getattr(request.user, "role", None) != "patient":
            return Response({"detail": "Only patients can read their access log."}, status=status.HTTP_403_FORBIDDEN)
        page = min(max(parse_int(request.query_params.get("page"), 1), 1), MAX_PAGE)
        page_size = parse_int(request.query_params.get("page_size"), DEFAULT_PAGE_SIZE)
        page_size = min(page_size if page_size >= 1 else DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE)
        events = AuditEvent.objects.filter(patient_id=request.user.pk)
        rows = list(events[(page - 1) * page_size : page * page_size])
        users = User.objects.in_bulk({e.actor_id for e in rows})
        items = []
        for e in rows:
            actor = users.get(e.actor_id)
            items.append(
                {
                    "id": e.pk,
                    "occurred_at": e.occurred_at,
                    "actor_name": (actor.get_full_name() or actor.username) if actor else "Deleted user",
                    "actor_role": e.actor_role,
                    "action": e.action,
                    "resource_label": resource_label(e.resource),
                    "outcome": e.outcome,
                }
            )
        return Response({"items": items, "total": events.count()})
