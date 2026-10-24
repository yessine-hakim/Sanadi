from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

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
        try:
            policy.apply_grants(request.user, body.validated_data["grants"])
        except policy.ConsentError as e:
            return Response({"detail": "invalid_consent", "kinds": e.kinds}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_state(request.user))
