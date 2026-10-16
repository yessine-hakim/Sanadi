"""Audit-log writer for patient-data access. Mirrors django_app/audit/recording.py (parity pinned by
backend/contract_tests/test_audit_parity.py). Synchronous: call it only from plain `def` code paths."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from core.db import get_connection_pool

logger = logging.getLogger(__name__)

_scope: ContextVar = ContextVar("audit_scope", default=None)


@contextmanager
def scope_context(scope):
    token = _scope.set(scope)
    try:
        yield
    finally:
        _scope.reset(token)


class AuditScopeMiddleware:
    """Pure ASGI: keeps the request's scope (method and, once routed, the route; websockets have no method, so they read as "view") for the audit writer."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        with scope_context(scope):
            await self.app(scope, receive, send)


def action_for(method: str, resource: str) -> str:
    if resource.endswith(("-download", "_download")):
        return "download"
    method = (method or "").upper()
    if method in ("POST", "PUT", "PATCH"):
        return "change"
    if method == "DELETE":
        return "delete"
    return "view"


def _actor_id(claims: dict) -> int:
    # Not core.patient_access.claim_user_id: patient_access imports this module.
    try:
        return int(claims.get("user_id") or claims.get("sub") or 0)
    except (TypeError, ValueError):
        return 0


def record_access(claims: dict, patient_id: int, outcome: str) -> None:
    scope = _scope.get()
    if scope is None:
        return
    try:
        route = scope.get("route")
        resource = (getattr(route, "name", None) or scope.get("path") or "")[:64]
        action = action_for(scope.get("method", "GET"), resource)
        pool = get_connection_pool()
        if pool is None:
            logger.error("audit write skipped: DB pool unavailable")
            return
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO audit_auditevent (occurred_at, actor_id, actor_role, patient_id, action, resource, outcome) "
                    "VALUES (now(), %s, %s, %s, %s, %s, %s)",
                    (_actor_id(claims), str(claims.get("role") or "")[:16], patient_id, action, resource, outcome),
                )
    except Exception as exc:
        logger.error("audit write failed (%s)", type(exc).__name__)  # never the message: it can echo the row
