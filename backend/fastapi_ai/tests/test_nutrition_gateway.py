"""Meal-photo analysis goes through the AI gateway (core.llm)."""

from __future__ import annotations

import asyncio
import io
import json
import os

import pytest
from fastapi import UploadFile

from core import llm

# pipeline_nutrition calls load_dotenv() at import; keep that from leaking real keys into other tests.
_env = dict(os.environ)
from nutrition import router as nutrition_router  # noqa: E402
from nutrition.pipeline_nutrition import PipelineNutrition  # noqa: E402

os.environ.clear()
os.environ.update(_env)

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

    out = _pipeline().identifier_ingredients_groq(image, user_id=4)

    assert out == _VISION
    args, kwargs = calls[0]
    assert args[0] == "large"
    assert kwargs["feature"] == "meal_vision" and kwargs["user_id"] == 4 and kwargs["max_tokens"] == 1024
    assert len(kwargs["images"]) == 1 and kwargs["images"][0].startswith("data:image/png;base64,")


def test_nutrition_analysis_uses_large_tier_and_validates_schema(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result(json.dumps(_NUTRITION)))
    dets = [{"ingredient": "rice", "surface_pct": 5.0}]

    out = _pipeline().analyser_nutrition_groq("couscous", dets, {"age": 50}, user_id=4)

    assert out == _NUTRITION
    args, kwargs = calls[0]
    assert args[0] == "large"
    assert kwargs["feature"] == "meal_nutrition" and kwargs["user_id"] == 4
    assert kwargs["temperature"] == 0.3 and kwargs["max_tokens"] == 2048

    monkeypatch.setattr(llm, "chat", lambda *a, **k: _result(json.dumps({"summary": "x"})))
    with pytest.raises(ValueError):
        _pipeline().analyser_nutrition_groq("couscous", dets, {}, user_id=4)


def test_user_id_forwarded_from_analyser(monkeypatch, image):
    seen = {}
    p = _pipeline()
    p._yolo_backend = "groq_only"

    def vision(path, user_id=None):
        seen["vision"] = user_id
        return _VISION

    monkeypatch.setattr(p, "identifier_ingredients_groq", vision)
    monkeypatch.setattr(p, "detecter_ingredients_yolo", lambda *a, **k: [])
    monkeypatch.setattr(p, "segmenter_ingredients_sam", lambda *a, **k: [])

    def nutrition(dish, dets, profil, user_id=None):
        seen["nutrition"] = user_id
        return _NUTRITION

    monkeypatch.setattr(p, "analyser_nutrition_groq", nutrition)

    p.analyser(image, {}, user_id=9)

    assert seen == {"vision": 9, "nutrition": 9}


def test_init_raises_environment_error_when_unconfigured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    with pytest.raises(EnvironmentError, match="Azure OpenAI"):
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
