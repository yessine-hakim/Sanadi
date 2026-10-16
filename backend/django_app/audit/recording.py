from __future__ import annotations

import logging
from collections.abc import Iterable
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import transaction

from .models import AuditEvent

logger = logging.getLogger(__name__)

_current_request: ContextVar = ContextVar("audit_request", default=None)


@contextmanager
def request_context(request):
    token = _current_request.set(request)
    try:
        yield
    finally:
        _current_request.reset(token)


def action_for(method: str, resource: str) -> str:
    if resource.endswith(("-download", "_download")):
        return AuditEvent.Action.DOWNLOAD.value
    method = (method or "").upper()
    if method in ("POST", "PUT", "PATCH"):
        return AuditEvent.Action.CHANGE.value
    if method == "DELETE":
        return AuditEvent.Action.DELETE.value
    return AuditEvent.Action.VIEW.value


def _rows(actor, patient_ids, outcome):
    request = _current_request.get()
    if request is None:
        return []
    match = getattr(request, "resolver_match", None)
    resource = (getattr(match, "url_name", None) or request.path or "")[:64]
    action = action_for(request.method, resource)
    role = (getattr(actor, "role", "") or "")[:16]
    return [
        AuditEvent(actor_id=actor.pk, actor_role=role, patient_id=pid, action=action, resource=resource, outcome=outcome)
        for pid in patient_ids
    ]


def _write(actor, patient_ids, outcome) -> None:
    try:
        rows = _rows(actor, list(patient_ids), outcome)
        if rows:
            with transaction.atomic():  # a savepoint: a database error must not poison the caller's transaction
                AuditEvent.objects.bulk_create(rows)
    except Exception as exc:
        # Never the message or traceback: a database error can echo the failing row.
        logger.error("audit write failed (actor=%s, %s)", getattr(actor, "pk", None), type(exc).__name__)


def record_access(actor, patient_id, outcome) -> None:
    _write(actor, [patient_id], outcome)


def record_scope_access(actor, patient_ids: Iterable[int]) -> None:
    _write(actor, patient_ids, AuditEvent.Outcome.ALLOWED.value)
