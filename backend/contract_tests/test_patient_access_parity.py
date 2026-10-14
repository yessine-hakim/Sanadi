"""Django's and FastAPI's patient-access rules must agree on every actor/patient pair.

Django: users.access.can_access_patient_documents (ORM). FastAPI: core.patient_access.assert_patient_access
(raw SQL). Rows are seeded with the ORM and COMMITTED, because FastAPI's pool uses its own connections.
Every user carries a per-run username prefix and is deleted (cascading to profiles and links) on teardown.

To extend the matrix when a relationship type is added (a new role, link table or link status):
  1. seed the new actors/links in ``seeded`` (users named ``<prefix><name>``) and add each actor to ROLES;
  2. add one ``(actor, target)`` row to CASES for every allowed and denied situation the new rule creates;
  3. if either service needs a new role/status branch, change both and keep this test green.
"""
from __future__ import annotations

import uuid

import pytest
from django.contrib.auth import get_user_model
from fastapi import HTTPException

from core.patient_access import assert_patient_access
from users.access import can_access_patient_documents
from users.models import DoctorProfile, LinkStatus, PatientCaregiverLink, PatientDoctorLink

User = get_user_model()

ROLES = {
    "patient_a": "patient",
    "patient_b": "patient",
    "doctor_verified": "doctor",
    "doctor_unverified": "doctor",
    "caregiver_accepted": "caregiver",
    "caregiver_pending": "caregiver",
    "caregiver_unlinked": "caregiver",
}

# (actor, target patient, label). Doctors and the accepted/pending caregivers are linked to patient_a only.
CASES = [
    ("patient_a", "patient_a", "patient self"),
    ("patient_a", "patient_b", "patient other"),
    ("patient_b", "patient_a", "patient other (reverse)"),
    ("doctor_verified", "patient_a", "verified doctor linked"),
    ("doctor_verified", "patient_b", "verified doctor unlinked"),
    ("doctor_unverified", "patient_a", "unverified doctor linked"),
    ("doctor_unverified", "patient_b", "unverified doctor unlinked"),
    ("caregiver_accepted", "patient_a", "caregiver accepted"),
    ("caregiver_accepted", "patient_b", "caregiver accepted, other patient"),
    ("caregiver_pending", "patient_a", "caregiver pending"),
    ("caregiver_unlinked", "patient_a", "caregiver unlinked"),
]


@pytest.fixture
def seeded(pg_pool):
    prefix = f"parity_{uuid.uuid4().hex[:8]}_"
    try:
        users = {
            name: User.objects.create_user(username=prefix + name, password=None, role=role)
            for name, role in ROLES.items()
        }
        for name, verified in (("doctor_verified", True), ("doctor_unverified", False)):
            DoctorProfile.objects.create(user=users[name], is_verified=verified)
            PatientDoctorLink.objects.create(patient=users["patient_a"], doctor=users[name])
        for name, status in (("caregiver_accepted", LinkStatus.ACCEPTED), ("caregiver_pending", LinkStatus.PENDING)):
            PatientCaregiverLink.objects.create(patient=users["patient_a"], caregiver=users[name], status=status)
        yield users
    finally:
        # Backstop by prefix as well, in case the seed itself half-failed.
        User.objects.filter(username__startswith=prefix).delete()


def _fastapi_allows(actor, patient_pk: int) -> bool:
    try:
        assert_patient_access({"user_id": actor.pk, "role": actor.role}, patient_pk)
    except HTTPException as exc:
        assert exc.status_code == 403
        return False
    return True


def _outcomes(users):
    return {
        (actor, target): (
            bool(can_access_patient_documents(users[actor], users[target].pk)),
            _fastapi_allows(users[actor], users[target].pk),
        )
        for actor, target, _ in CASES
    }


@pytest.mark.parametrize("actor,target", [pytest.param(a, t, id=label) for a, t, label in CASES])
def test_django_and_fastapi_agree(seeded, actor, target):
    patient_pk = seeded[target].pk
    django_allows = bool(can_access_patient_documents(seeded[actor], patient_pk))
    assert django_allows == _fastapi_allows(seeded[actor], patient_pk), f"{actor} -> {target}: services disagree"


def test_matrix_has_allowed_and_denied_outcomes(seeded):
    results = {django for django, _ in _outcomes(seeded).values()}
    assert results == {True, False}
