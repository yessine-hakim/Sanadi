"""Every POST and websocket route under an AI prefix checks consent, or is exempt with a reason."""

import ast
import inspect
import textwrap

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from core import consent
from core.internal_auth import require_internal_key
from core.security import get_current_claims
from main import app
from monitoring import router as monitoring_router
from psychology import router as psychology_router

PREFIXES = ("/psychology", "/nutrition", "/screening", "/clinic", "/wellness", "/monitoring", "/extraction", "/agent")
CONSENT_EXEMPT = {"/psychology/knowledge/reindex": "internal maintenance, no patient data"}


def _routes():
    for top in app.routes:  # included routers are nested; the agent prefix is added at include time
        prefix = top.include_context.prefix if hasattr(top, "include_context") else ""
        for r in getattr(top, "original_router", top).routes if hasattr(top, "original_router") else [top]:
            if (prefix + r.path).startswith(PREFIXES) and (
                isinstance(r, APIWebSocketRoute) or (isinstance(r, APIRoute) and "POST" in r.methods)
            ):
                yield prefix + r.path, r


NAMES = {"assert_consent", "assert_patient_consent"}
ROUTE_FLOOR = 23  # raise this when you add an AI route, so a dropped route cannot go unnoticed


def calls_consent(fn) -> bool:
    """True when the function body references a consent check (a call, or passed to to_thread)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    return any(
        (isinstance(n, ast.Name) and n.id in NAMES) or (isinstance(n, ast.Attribute) and n.attr in NAMES)
        for n in ast.walk(tree)
    )


def test_helper_ignores_comments_and_lookalikes():
    def commented():
        """assert_consent(claims)"""
        # assert_consent(claims)
        return not_assert_consent(1)  # noqa: F821

    def real():
        assert_consent({})  # noqa: F821

    assert not calls_consent(commented)
    assert calls_consent(real)


def test_every_ai_route_checks_consent():
    routes = dict(_routes())
    assert len(routes) >= ROUTE_FLOOR, f"found {len(routes)} routes; if routes were removed on purpose lower ROUTE_FLOOR"
    assert set(CONSENT_EXEMPT) <= set(routes), "a CONSENT_EXEMPT path no longer exists"
    unchecked = [p for p, r in routes.items() if p not in CONSENT_EXEMPT and not calls_consent(r.endpoint)]
    assert not unchecked, unchecked


def _grant_only_ai(monkeypatch):
    monkeypatch.setattr(consent, "_latest", lambda uid, kind: (True, consent.CURRENT_VERSION) if kind == "ai_processing" else None)


@pytest.mark.real_consent
def test_voice_transcribe_without_voice_consent_is_403(monkeypatch):
    _grant_only_ai(monkeypatch)
    a = FastAPI()
    a.include_router(psychology_router.router)
    a.dependency_overrides[get_current_claims] = lambda: {"role": "patient", "user_id": 4}
    r = TestClient(a, raise_server_exceptions=False).post(
        "/psychology/voice/transcribe", files={"audio": ("a.wav", b"x", "audio/wav")}
    )
    assert r.status_code == 403
    assert "consent_required" in r.text


@pytest.mark.real_consent
def test_voice_speak_without_voice_consent_is_403(monkeypatch):
    _grant_only_ai(monkeypatch)
    a = FastAPI()
    a.include_router(psychology_router.router)
    a.dependency_overrides[get_current_claims] = lambda: {"role": "patient", "user_id": 4}
    r = TestClient(a, raise_server_exceptions=False).post("/psychology/voice/speak", json={"text": "hi"})
    assert r.status_code == 403
    assert "consent_required" in r.text


@pytest.mark.real_consent
def test_emotion_websocket_without_camera_closes_4403(monkeypatch):
    _grant_only_ai(monkeypatch)
    monkeypatch.setattr(psychology_router, "assert_patient_access", lambda claims, patient_id: None)
    monkeypatch.setattr(psychology_router, "decode_access_token", lambda token: {"role": "patient", "user_id": 4})
    a = FastAPI()
    a.include_router(psychology_router.router)
    with pytest.raises(WebSocketDisconnect) as exc:
        with TestClient(a).websocket_connect("/psychology/ws/emotion/4?token=t") as ws:
            ws.receive_text()
    assert exc.value.code == 4403


@pytest.mark.real_consent
def test_emotion_websocket_closes_4403_when_consent_is_withdrawn(monkeypatch):
    rows = iter([(True, consent.CURRENT_VERSION)] * 2 + [None] * 2)  # accept checks ai+camera, the re-check finds none
    monkeypatch.setattr(consent, "_latest", lambda uid, kind: next(rows))
    monkeypatch.setattr(psychology_router, "CONSENT_RECHECK_S", 0)
    monkeypatch.setattr(psychology_router, "assert_patient_access", lambda claims, patient_id: None)
    monkeypatch.setattr(psychology_router, "decode_access_token", lambda token: {"role": "patient", "user_id": 4})
    a = FastAPI()
    a.include_router(psychology_router.router)
    with pytest.raises(WebSocketDisconnect) as exc:
        with TestClient(a).websocket_connect("/psychology/ws/emotion/4?token=t") as ws:
            ws.send_json({"frame_base64": ""})
            ws.receive_json()
    assert exc.value.code == 4403


@pytest.mark.real_consent
def test_refresh_tier_without_consent_is_403(monkeypatch):
    monkeypatch.setattr(consent, "_latest", lambda uid, kind: None)
    a = FastAPI()
    a.include_router(monitoring_router.router)
    a.dependency_overrides[require_internal_key] = lambda: None
    r = TestClient(a, raise_server_exceptions=False).post("/monitoring/internal/refresh-tier/7")
    assert r.status_code == 403
