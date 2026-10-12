from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.llm import AIQuotaExceeded, AIUnavailable
from core.llm_http import register_ai_error_handlers


def _client() -> TestClient:
    app = FastAPI()
    register_ai_error_handlers(app)

    @app.get("/quota")
    def quota():
        raise AIQuotaExceeded()

    @app.get("/down")
    def down():
        raise AIUnavailable()

    return TestClient(app)


def test_quota_exceeded_returns_429_with_message():
    r = _client().get("/quota")
    assert r.status_code == 429
    assert r.json() == {"detail": "Daily AI usage limit reached. Try again tomorrow."}


def test_unavailable_returns_503_with_message():
    r = _client().get("/down")
    assert r.status_code == 503
    assert r.json() == {"detail": "AI service temporarily unavailable."}
