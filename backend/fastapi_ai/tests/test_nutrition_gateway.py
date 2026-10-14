"""Meal-photo analysis goes through the AI gateway (core.llm)."""

from __future__ import annotations

import asyncio
import io
import json
import os

import pytest
from fastapi import UploadFile

from core import llm

# pipeline_nutrition calls load_dotenv() at import; no-op it so real .env keys don't leak into other tests.
import dotenv  # noqa: E402

_real_load_dotenv = dotenv.load_dotenv
dotenv.load_dotenv = lambda *a, **k: False
try:
    from nutrition import router as nutrition_router  # noqa: E402
    from nutrition.pipeline_nutrition import PipelineNutrition  # noqa: E402
finally:
    dotenv.load_dotenv = _real_load_dotenv

_VISION = {"dish": "couscous", "ingredients": ["rice", "lamb", "carrot"], "confidence": "high"}
_NUTRITION = {
    "summary": "s",
    "dish_type": "main",
    "ingredients_analysis": [],
    "global_assessment": {"total_calories": "500", "total_glycemic_load": "low", "risk_level": "green", "explanation": "e"},
    "recommendations": [],
    "healthy_alternatives": [],
}


def _result(text):
    return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")


def _pipeline():
    return object.__new__(PipelineNutrition)


@pytest.fixture
def image(tmp_path):
    p = tmp_path / "meal.png"
    p.write_bytes(b"\x89PNG-bytes")
    return str(p)


def test_ingredient_vision_sends_image_and_uses_large_tier(monkeypatch, image):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result("```json\n" + json.dumps(_VISION) + "\n```"))

    out = _pipeline().identifier_ingredients(image, user_id=4)

    assert out == _VISION
    args, kwargs = calls[0]
    assert args[0] == "large"
    assert kwargs["feature"] == "meal_vision" and kwargs["user_id"] == 4 and kwargs["max_tokens"] == 1024
    assert len(kwargs["images"]) == 1 and kwargs["images"][0].startswith("data:image/png;base64,")


def test_nutrition_analysis_uses_large_tier_and_validates_schema(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result(json.dumps(_NUTRITION)))
    dets = [{"ingredient": "rice", "surface_pct": 5.0}]

    out = _pipeline().analyser_nutrition("couscous", dets, {"age": 50}, user_id=4)

    assert out == _NUTRITION
    args, kwargs = calls[0]
    assert args[0] == "large"
    assert kwargs["feature"] == "meal_nutrition" and kwargs["user_id"] == 4
    assert kwargs["temperature"] == 0.3 and kwargs["max_tokens"] == 2048

    monkeypatch.setattr(llm, "chat", lambda *a, **k: _result(json.dumps({"summary": "x"})))
    with pytest.raises(ValueError):
        _pipeline().analyser_nutrition("couscous", dets, {}, user_id=4)


def test_user_id_forwarded_from_analyser(monkeypatch, image):
    seen = {}
    p = _pipeline()
    p._yolo_backend = "vision_only"

    def vision(path, user_id=None):
        seen["vision"] = user_id
        return _VISION

    monkeypatch.setattr(p, "identifier_ingredients", vision)
    monkeypatch.setattr(p, "detecter_ingredients_yolo", lambda *a, **k: [])
    monkeypatch.setattr(p, "segmenter_ingredients_sam", lambda *a, **k: [])

    def nutrition(dish, dets, profil, user_id=None):
        seen["nutrition"] = user_id
        return _NUTRITION

    monkeypatch.setattr(p, "analyser_nutrition", nutrition)

    p.analyser(image, {}, user_id=9)

    assert seen == {"vision": 9, "nutrition": 9}


def test_init_raises_environment_error_when_unconfigured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    with pytest.raises(EnvironmentError, match="LLM gateway is not configured"):
        PipelineNutrition()


@pytest.mark.parametrize("exc", [llm.AIQuotaExceeded("cap"), llm.AIUnavailable("down")])
def test_quota_exceeded_propagates_through_route(exc):
    class Boom:
        def analyser(self, *a, **k):
            assert k["user_id"] == 3
            raise exc

    profil = json.dumps({"age": 50, "weight_kg": 70, "height_cm": 170, "diabetes_type": "Type 2"})
    upload = UploadFile(file=io.BytesIO(b"x"), filename="meal.png")
    call = nutrition_router.analyse_meal(
        image=upload, profil=profil, claims={"sub": "3", "role": "patient", "user_id": 3}, _pipeline=Boom()
    )
    with pytest.raises(type(exc)):
        asyncio.run(call)


def test_get_pipeline_maps_unconfigured_to_ai_unavailable(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    monkeypatch.setattr(nutrition_router, "pipeline", None)
    with pytest.raises(llm.AIUnavailable):
        nutrition_router.get_pipeline()


def test_upload_is_saved_under_a_server_generated_name(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    seen = []

    class Recorder:
        def analyser(self, path, *a, **k):
            seen.append(path)
            return {}

    profil = json.dumps({"age": 50, "weight_kg": 70, "height_cm": 170, "diabetes_type": "Type 2"})
    for name in ("../../etc/x.PNG", "../../etc/x.PNG", "meal.exe"):
        upload = UploadFile(file=io.BytesIO(b"x"), filename=name)
        asyncio.run(nutrition_router.analyse_meal(
            image=upload, profil=profil, claims={"sub": "3", "role": "patient", "user_id": 3}, _pipeline=Recorder()
        ))

    tmp_dir = (tmp_path / "tmp").resolve()
    assert all(os.path.dirname(os.path.realpath(p)) == str(tmp_dir) for p in seen)
    assert len(set(seen)) == 3
    assert [os.path.splitext(p)[1] for p in seen] == [".png", ".png", ".jpg"]


@pytest.mark.parametrize("value", ["vision_only", "skip_yolo", "groq_only", "groq"])
def test_vision_only_backend_and_its_legacy_aliases(monkeypatch, value):
    from nutrition.pipeline_nutrition import _nutrition_yolo_backend

    monkeypatch.setenv("NUTRITION_YOLO_BACKEND", value)
    assert _nutrition_yolo_backend() == "vision_only"
