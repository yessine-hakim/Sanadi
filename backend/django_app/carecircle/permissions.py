from __future__ import annotations

from rest_framework.permissions import BasePermission

from users.models import UserRole


class _HasRole(BasePermission):
    role: str

    def has_permission(self, request, view) -> bool:
        return getattr(request.user, "role", None) == self.role


class IsPatient(_HasRole):
    role = UserRole.PATIENT
    message = "Only patients can perform this action."


class IsDoctor(_HasRole):
    role = UserRole.DOCTOR
    message = "Only doctors can perform this action."


class IsCaregiver(_HasRole):
    role = UserRole.CAREGIVER
    message = "Only caregivers can perform this action."
