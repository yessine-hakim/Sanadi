from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from core.config import settings
from extraction import router as extraction_router_module

_REACHED_PIPELINE = 418  # the fake pipeline answers with this, so the test does not depend on the response schema


def _client(monkeypatch, calls: list[int]) -> TestClient:
    async def fake_extract(content, mime_type, **_):
        calls.append(len(content))
        raise HTTPException(status_code=_REACHED_PIPELINE)

    monkeypatch.setattr(extraction_router_module, "extract_document_payload", fake_extract)
    monkeypatch.setattr(settings, "upload_max_mb", 1)
    app = FastAPI()
    app.include_router(extraction_router_module.router)
    return TestClient(app)


def _auth(jwt_signer, role: str = "patient") -> dict[str, str]:
    return {"Authorization": f"Bearer {jwt_signer.token({'role': role})}"}


def test_file_at_the_limit_is_accepted(monkeypatch, jwt_signer):
    calls: list[int] = []
    body = b"x" * (1024 * 1024)
    response = _client(monkeypatch, calls).post(
        "/extraction/extract", files={"file": ("a.pdf", body, "application/pdf")}, headers=_auth(jwt_signer)
    )
    assert response.status_code == _REACHED_PIPELINE
    assert calls == [1024 * 1024]


def test_file_one_byte_over_the_limit_is_413(monkeypatch, jwt_signer):
    calls: list[int] = []
    body = b"x" * (1024 * 1024 + 1)
    response = _client(monkeypatch, calls).post(
        "/extraction/extract", files={"file": ("a.pdf", body, "application/pdf")}, headers=_auth(jwt_signer)
    )
    assert response.status_code == 413
    assert calls == []


def test_service_token_reaches_the_pipeline(monkeypatch, jwt_signer):
    calls: list[int] = []
    response = _client(monkeypatch, calls).post(
        "/extraction/extract",
        files={"file": ("a.pdf", b"x", "application/pdf")},
        headers=_auth(jwt_signer, "service"),
    )
    assert response.status_code == _REACHED_PIPELINE
    assert calls == [1]
