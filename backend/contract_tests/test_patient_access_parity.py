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

# (actor, target patient, label, expected). Doctors and the accepted/pending caregivers are linked to
# patient_a only. `expected` is the rule itself, so two services that regress the same way still fail.
CASES = [
    ("patient_a", "patient_a", "patient self", True),
    ("patient_a", "patient_b", "patient other", False),
    ("patient_b", "patient_a", "patient other (reverse)", False),
    ("doctor_verified", "patient_a", "verified doctor linked", True),
    ("doctor_verified", "patient_b", "verified doctor unlinked", False),
    ("doctor_unverified", "patient_a", "unverified doctor linked", False),
    ("doctor_unverified", "patient_b", "unverified doctor unlinked", False),
    ("caregiver_accepted", "patient_a", "caregiver accepted", True),
    ("caregiver_accepted", "patient_b", "caregiver accepted, other patient", False),
    ("caregiver_pending", "patient_a", "caregiver pending", False),
    ("caregiver_unlinked", "patient_a", "caregiver unlinked", False),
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


def _both(users, actor, target) -> tuple[bool, bool]:
    patient_pk = users[target].pk
    return bool(can_access_patient_documents(users[actor], patient_pk)), _fastapi_allows(users[actor], patient_pk)


@pytest.mark.parametrize(
    "actor,target,expected", [pytest.param(a, t, e, id=label) for a, t, label, e in CASES]
)
def test_django_and_fastapi_agree_and_match_the_rule(seeded, actor, target, expected):
    django_allows, fastapi_allows = _both(seeded, actor, target)
    assert django_allows == fastapi_allows, f"{actor} -> {target}: django={django_allows} fastapi={fastapi_allows}"
    assert (django_allows, fastapi_allows) == (expected, expected), f"{actor} -> {target}: expected {expected}"


def test_matrix_has_allowed_and_denied_outcomes(seeded):
    seen = {outcome for actor, target, _, _ in CASES for outcome in _both(seeded, actor, target)}
    assert seen == {True, False}  # neither service is all-allow or all-deny across the matrix
