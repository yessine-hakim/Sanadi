import asyncio
import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient

from core import audit, patient_access


class _Cursor:
    def __init__(self, rows, fail):
        self.rows, self.fail = rows, fail

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if self.fail:
            raise RuntimeError("boom")
        self.rows.append((sql, params))


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self._cursor


class _Pool:
    def __init__(self, rows, fail=False):
        self.rows, self.fail = rows, fail

    def connection(self, **_):
        return _Conn(_Cursor(self.rows, self.fail))


@pytest.fixture
def rows(monkeypatch):
    captured: list = []
    monkeypatch.setattr(audit, "get_connection_pool", lambda: _Pool(captured))
    return captured


def _scope(method="GET", name="priority_review"):
    return {"type": "http", "method": method, "path": "/clinic/x", "route": SimpleNamespace(name=name)}


def _link(monkeypatch, linked=True):
    monkeypatch.setattr(patient_access, "_doctor_linked_to_patient", lambda d, p: linked)


DOCTOR = {"user_id": 7, "role": "doctor"}


def test_action_for_mapping():
    assert audit.action_for("GET", "x") == "view"
    assert audit.action_for("head", "x") == "view"
    assert audit.action_for("POST", "x") == "change"
    assert audit.action_for("PUT", "x") == "change"
    assert audit.action_for("PATCH", "x") == "change"
    assert audit.action_for("DELETE", "x") == "delete"
    assert audit.action_for("GET", "report-download") == "download"
    assert audit.action_for("GET", "report_download") == "download"
    assert audit.action_for("POST", "report-download") == "download"
    assert audit.action_for("OPTIONS", "x") == "view"


def test_allowed_third_party_access_writes_one_row(monkeypatch, rows):
    _link(monkeypatch)
    with audit.scope_context(_scope()):
        patient_access.assert_patient_access(DOCTOR, 3)
    assert len(rows) == 1
    sql, params = rows[0]
    assert "INSERT INTO audit_auditevent" in sql
    assert params == (7, "doctor", 3, "view", "priority_review", "allowed")


def test_denial_raises_and_writes_a_denied_row(monkeypatch, rows):
    _link(monkeypatch, linked=False)
    with audit.scope_context(_scope()):
        with pytest.raises(HTTPException) as exc:
            patient_access.assert_patient_access(DOCTOR, 3)
    assert exc.value.status_code == 403
    assert [r[1] for r in rows] == [(7, "doctor", 3, "view", "priority_review", "denied")]


def test_patient_own_access_writes_nothing(rows):
    with audit.scope_context(_scope()):
        patient_access.assert_patient_access({"user_id": 5, "role": "patient"}, 5)
    assert rows == []


def test_patient_on_another_patient_is_denied_and_logged(rows):
    with audit.scope_context(_scope()):
        with pytest.raises(HTTPException) as exc:
            patient_access.assert_patient_access({"user_id": 5, "role": "patient"}, 6)
    assert exc.value.status_code == 403
    assert [r[1] for r in rows] == [(5, "patient", 6, "view", "priority_review", "denied")]


def test_post_is_a_change(monkeypatch, rows):
    _link(monkeypatch)
    with audit.scope_context(_scope("POST")):
        patient_access.assert_patient_access(DOCTOR, 3)
    assert rows[0][1][3] == "change"


def test_resource_falls_back_to_the_path(monkeypatch, rows):
    _link(monkeypatch)
    with audit.scope_context({"type": "http", "method": "GET", "path": "/clinic/x"}):
        patient_access.assert_patient_access(DOCTOR, 3)
    assert rows[0][1][4] == "/clinic/x"


def test_actor_id_falls_back_to_sub_and_bad_ids_become_zero(monkeypatch, rows):
    _link(monkeypatch)
    with audit.scope_context(_scope()):
        patient_access.assert_patient_access({"sub": "9", "role": "doctor"}, 3)
        patient_access.assert_patient_access({"user_id": "nope", "role": "doctor"}, 3)
    assert [r[1][0] for r in rows] == [9, 0]


def test_no_scope_writes_nothing(monkeypatch, rows):
    _link(monkeypatch)
    patient_access.assert_patient_access(DOCTOR, 3)
    assert rows == []


class _RaisingPool:
    def connection(self, **_):
        raise RuntimeError("no connection")




@pytest.mark.parametrize(
    "pool",
    [lambda: None, lambda: _RaisingPool(), lambda: _Pool([], fail=True)],
    ids=["missing-pool", "connection-raises", "execute-raises"],
)
def test_fail_open(monkeypatch, caplog, pool):
    monkeypatch.setattr(audit, "get_connection_pool", pool)
    with caplog.at_level(logging.ERROR, logger="core.audit"):
        _link(monkeypatch)
        with audit.scope_context(_scope()):
            patient_access.assert_patient_access(DOCTOR, 3)  # allowed: still returns
        assert any(r.levelno >= logging.ERROR for r in caplog.records)
        caplog.clear()
        _link(monkeypatch, linked=False)
        with audit.scope_context(_scope()):
            with pytest.raises(HTTPException) as exc:
                patient_access.assert_patient_access(DOCTOR, 3)
        assert exc.value.status_code == 403
        assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_a_failing_write_logs_the_error_type_but_not_its_message(monkeypatch, caplog):
    class _Leaky(_Cursor):
        def execute(self, sql, params=None):
            raise RuntimeError("Failing row contains (42, 7)")

    class _LeakyPool:
        def connection(self, **_):
            return _Conn(_Leaky([], False))

    monkeypatch.setattr(audit, "get_connection_pool", lambda: _LeakyPool())
    with caplog.at_level(logging.ERROR, logger="core.audit"):
        with audit.scope_context(_scope()):
            audit.record_access(DOCTOR, 3, "allowed")
    assert "RuntimeError" in caplog.text
    assert "Failing row" not in caplog.text and "(42, 7)" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)


@pytest.mark.parametrize(
    "claims",
    [{"user_id": 4}, {"sub": "9"}, {"user_id": 4, "sub": "9"}, {"user_id": "nope"}, {"sub": "x"}, {}],
    ids=["user_id", "sub", "both", "garbage-user-id", "garbage-sub", "empty"],
)
def test_actor_id_matches_claim_user_id(claims):
    assert audit._actor_id(claims) == patient_access.claim_user_id(claims)


def test_middleware_sees_the_routed_scope_and_resets(monkeypatch, rows):
    _link(monkeypatch)
    app = FastAPI()
    app.add_middleware(audit.AuditScopeMiddleware)

    @app.get("/patients/{pid}/thing")
    def patient_thing(pid: int):
        patient_access.assert_patient_access(DOCTOR, pid)
        return {"ok": True}

    assert TestClient(app).get("/patients/3/thing").status_code == 200
    assert [r[1] for r in rows] == [(7, "doctor", 3, "view", "patient_thing", "allowed")]
    assert audit._scope.get() is None


def _ws_app():
    app = FastAPI()
    app.add_middleware(audit.AuditScopeMiddleware)

    @app.websocket("/ws/thing/{pid}")
    async def thing_stream(websocket: WebSocket, pid: int):
        try:
            await asyncio.to_thread(patient_access.assert_patient_access, DOCTOR, pid)
        except HTTPException:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        await websocket.send_json({"ok": True})
        await websocket.close()

    return app


def test_websocket_access_is_recorded_and_the_context_resets(monkeypatch, rows):
    _link(monkeypatch)
    with TestClient(_ws_app()).websocket_connect("/ws/thing/3") as ws:
        assert ws.receive_json() == {"ok": True}
    assert [r[1] for r in rows] == [(7, "doctor", 3, "view", "thing_stream", "allowed")]
    assert audit._scope.get() is None


def test_a_denied_websocket_attempt_is_recorded(monkeypatch, rows):
    _link(monkeypatch, linked=False)
    with pytest.raises(WebSocketDisconnect):
        with TestClient(_ws_app()).websocket_connect("/ws/thing/3"):
            pass
    assert [r[1] for r in rows] == [(7, "doctor", 3, "view", "thing_stream", "denied")]
    assert audit._scope.get() is None
