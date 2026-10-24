from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from monitoring.risk_refresh import trigger_fusion_refresh

from . import policy
from .api_schemas import ConsentStateSerializer, ConsentUpdateSerializer
from .models import ConsentRecord

HISTORY_LIMIT = 20


def _state(user):
    kinds = {}
    for kind in policy.allowed_kinds(user.role):
        row = policy.latest(user.pk, kind)
        kinds[kind] = {"granted": row.granted, "version": row.version, "at": row.created_at} if row else None
    history = [
        {"kind": r.kind, "granted": r.granted, "version": r.version, "at": r.created_at}
        for r in ConsentRecord.objects.filter(user=user)[:HISTORY_LIMIT]
    ]
    return {"version": policy.CURRENT_VERSION, "required_ok": policy.required_ok(user), "kinds": kinds, "history": history}


class ConsentView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=ConsentStateSerializer)
    def get(self, request):
        return Response(_state(request.user))

    @extend_schema(request=ConsentUpdateSerializer, responses=ConsentStateSerializer)
    def post(self, request):
        body = ConsentUpdateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        user = request.user
        had_ai = policy.has(user.pk, policy.Kind.AI_PROCESSING)
        try:
            policy.apply_grants(user, body.validated_data["grants"])
        except policy.ConsentError as e:
            return Response({"detail": "invalid_consent", "kinds": e.kinds}, status=status.HTTP_400_BAD_REQUEST)
        # Signup now precedes consent, so its tier ping is refused; the first AI grant gives a new patient a tier.
        if user.role == "patient" and not had_ai and policy.has(user.pk, policy.Kind.AI_PROCESSING):
            transaction.on_commit(lambda: trigger_fusion_refresh(int(user.pk)))
        return Response(_state(request.user))
