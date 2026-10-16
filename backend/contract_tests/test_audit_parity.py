"""Django and FastAPI must write the same audit rows for the same actor/patient pair.

Reuses the access-parity matrix and seed. Each backend runs with a stub route named ``documents-detail``
(Django: ``resolver_match.url_name``; FastAPI: ``scope["route"].name``). The audit table has no foreign
keys, so the rows are deleted explicitly on teardown.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from django.test import RequestFactory
from fastapi import HTTPException

from audit.models import AuditEvent
from audit.recording import request_context
from core.audit import scope_context
from core.patient_access import assert_patient_access
from users.access import can_access_patient_documents

from .test_patient_access_parity import CASES, ROLES, seeded  # noqa: F401  (seeded is a fixture)

RESOURCE = "documents-detail"
FIELDS = ("actor_id", "actor_role", "patient_id", "action", "resource", "outcome")


@pytest.fixture
def users(seeded):  # noqa: F811
    try:
        yield seeded
    finally:
        pks = [u.pk for u in seeded.values()]
        AuditEvent.objects.filter(actor_id__in=pks).delete()
        AuditEvent.objects.filter(patient_id__in=pks).delete()


def _take_rows(actor) -> list[tuple]:
    qs = AuditEvent.objects.filter(actor_id=actor.pk)
    rows = sorted(qs.values_list(*FIELDS))
    qs.delete()
    return rows


def _django_rows(actor, patient_pk, method, resource=RESOURCE):
    request = getattr(RequestFactory(), method.lower())("/api/v1/documents/1/")
    request.resolver_match = SimpleNamespace(url_name=resource)
    with request_context(request):
        can_access_patient_documents(actor, patient_pk)
    return _take_rows(actor)


def _fastapi_rows(actor, patient_pk, method, claims=None, resource=RESOURCE):
    scope = {"type": "http", "method": method, "path": "/x", "route": SimpleNamespace(name=resource)}
    claims = claims or {"user_id": actor.pk, "role": actor.role}
    with scope_context(scope):
        try:
            assert_patient_access(claims, patient_pk)
        except HTTPException:
            pass
    return _take_rows(actor)


@pytest.mark.parametrize("method,action", [("GET", "view"), ("POST", "change"), ("DELETE", "delete")])
@pytest.mark.parametrize("actor,target", [pytest.param(a, t, id=label) for a, t, label, _ in CASES])
def test_both_backends_write_the_same_rows(users, actor, target, method, action):
    patient_pk = users[target].pk
    django_rows = _django_rows(users[actor], patient_pk, method)
    fastapi_rows = _fastapi_rows(users[actor], patient_pk, method)
    assert django_rows == fastapi_rows
    if actor == target:  # a patient's own access is not logged
        assert fastapi_rows == []
    else:
        assert [r[3] for r in fastapi_rows] == [action]


@pytest.mark.parametrize("claim", ["user_id", "sub"])
def test_actor_id_is_parsed_the_same_from_either_claim(users, claim):
    actor, patient_pk = users["doctor_verified"], users["patient_a"].pk
    claims = {claim: str(actor.pk), "role": actor.role}
    assert _fastapi_rows(actor, patient_pk, "GET", claims) == _django_rows(actor, patient_pk, "GET")


@pytest.mark.parametrize(
    "resource,action,stored",
    [
        ("documents-download", "download", "documents-download"),
        ("x" * 100, "view", "x" * 64),
    ],
    ids=["download-resource", "overlong-resource-truncated"],
)
def test_resource_naming_and_truncation_agree(users, resource, action, stored):
    actor, patient_pk = users["doctor_verified"], users["patient_a"].pk
    django_rows = _django_rows(actor, patient_pk, "GET", resource=resource)
    fastapi_rows = _fastapi_rows(actor, patient_pk, "GET", resource=resource)
    assert django_rows == fastapi_rows
    assert [(r[3], r[4]) for r in fastapi_rows] == [(action, stored)]
