from rest_framework.exceptions import APIException
from rest_framework.permissions import SAFE_METHODS, BasePermission

from . import policy


class ConsentRequired(APIException):
    status_code = 403
    default_detail = {"detail": "consent_required", "missing": ["ai_processing"]}
    default_code = "consent_required"


class HasAIConsent(BasePermission):
    """Patients must have granted AI processing before any write that sends their data to the AI service."""

    def has_permission(self, request, view):
        user = request.user
        if request.method in SAFE_METHODS or getattr(user, "role", None) != "patient":
            return True
        if policy.has(user.pk, "ai_processing"):
            return True
        raise ConsentRequired()
