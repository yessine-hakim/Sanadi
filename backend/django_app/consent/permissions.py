from rest_framework.exceptions import APIException
from rest_framework.permissions import SAFE_METHODS, BasePermission

from . import policy


class ConsentRequired(APIException):
    status_code = 403
    default_detail = {"detail": "consent_required", "missing": ["ai_processing"]}
    default_code = "consent_required"


class HasAIConsent(BasePermission):
    """The actor's required consent (patient: AI processing; doctor, caregiver: terms) before any AI write."""

    def has_permission(self, request, view):
        user = request.user
        if request.method in SAFE_METHODS or policy.required_ok(user):
            return True
        raise ConsentRequired({"detail": "consent_required", "missing": policy.missing_required(user)})
