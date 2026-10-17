"""Image routes reject uploads over UPLOAD_MAX_MB with 413 before any model sees them."""

import io
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.testclient import TestClient

from clinic import router as clinic_router
from core.config import settings
from core.security import get_current_claims
from screening import router as screening_router

ROUTES = [
    ("doctor", "/clinic/dfu-segmentation/infer"),
    ("doctor", "/clinic/dfu-segmentation/xai"),
    ("doctor", "/clinic/thermal-foot/infer"),
    ("doctor", "/clinic/thermal-foot/gradcam"),
    ("doctor", "/clinic/retinopathy/infer"),
    ("doctor", "/clinic/retinopathy/gradcam"),
    ("patient", "/screening/tongue/infer"),
    ("patient", "/screening/tongue/gradcam"),
    ("patient", "/screening/cataract/infer"),
    ("patient", "/screening/cataract/gradcam"),
]


@pytest.mark.parametrize("role, path", ROUTES)
def test_image_one_byte_over_the_limit_is_413(monkeypatch, role, path):
    monkeypatch.setattr(settings, "upload_max_mb", 1)
    monkeypatch.setattr(clinic_router, "assert_patient_access", lambda claims, patient_id: None)
    app = FastAPI()
    app.include_router(clinic_router.router)
    app.include_router(screening_router.router)
    app.dependency_overrides[get_current_claims] = lambda: {"role": role, "user_id": 4}

    r = TestClient(app, raise_server_exceptions=False).post(
        path, files={"image": ("a.png", b"x" * (1024 * 1024 + 1), "image/png")}, data={"patient_id": "4"}
    )

    assert r.status_code == 413


def test_meal_photo_one_byte_over_the_limit_is_413_and_never_analysed(monkeypatch):
    from nutrition import router as nutrition_router

    analysed = []
    pipeline = SimpleNamespace(analyser=lambda path, *a, **k: analysed.append(path) or {})
    monkeypatch.setattr(settings, "upload_max_mb", 1)
    app = FastAPI()
    app.include_router(nutrition_router.router)
    app.dependency_overrides[get_current_claims] = lambda: {"role": "patient", "user_id": 4}
    app.dependency_overrides[nutrition_router.get_pipeline] = lambda: pipeline
    profile = '{"age": 50, "weight_kg": 80, "height_cm": 170, "diabetes_type": "Type 2"}'

    r = TestClient(app, raise_server_exceptions=False).post(
        "/nutrition/analyse", files={"image": ("a.png", b"x" * (1024 * 1024 + 1), "image/png")}, data={"profil": profile}
    )

    assert r.status_code == 413
    assert analysed == []


def test_read_upload_returns_a_file_at_the_limit(monkeypatch):
    from core.uploads import read_upload

    monkeypatch.setattr(settings, "upload_max_mb", 1)
    body = b"x" * (1024 * 1024)
    assert read_upload(UploadFile(io.BytesIO(body))) == body


def test_read_upload_rejects_one_byte_over(monkeypatch):
    from core.uploads import read_upload

    monkeypatch.setattr(settings, "upload_max_mb", 1)
    with pytest.raises(HTTPException) as exc:
        read_upload(UploadFile(io.BytesIO(b"x" * (1024 * 1024 + 1))))
    assert exc.value.status_code == 413
