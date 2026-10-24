"""Every POST and websocket route under an AI prefix checks consent, or is exempt with a reason."""

import inspect
import re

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


def test_every_ai_route_checks_consent():
    routes = list(_routes())
    assert routes
    unchecked = [
        path
        for path, r in routes
        if path not in CONSENT_EXEMPT
        and not re.search(r"assert_(patient_)?consent", inspect.getsource(r.endpoint))
    ]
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
def test_refresh_tier_without_consent_is_403(monkeypatch):
    monkeypatch.setattr(consent, "_latest", lambda uid, kind: None)
    a = FastAPI()
    a.include_router(monitoring_router.router)
    a.dependency_overrides[require_internal_key] = lambda: None
    r = TestClient(a, raise_server_exceptions=False).post("/monitoring/internal/refresh-tier/7")
    assert r.status_code == 403
