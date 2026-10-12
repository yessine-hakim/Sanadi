"""Wellness plans go through the AI gateway (core.llm)."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from core import llm
from wellness import router as wellness_router
from wellness import weekly_wellness_pipeline as pipe
from wellness.weekly_wellness_schema import WeeklyWellnessPlanRequest


def _req(**over):
    base = dict(patient_id=7, age=50, weight_kg=80, height_cm=170, bmi=27.7, diabetes_type="Type 2", week_start="2026-05-05")
    return WeeklyWellnessPlanRequest(**{**base, **over})


def _result(payload):
    return llm.ChatResult(text=json.dumps(payload), prompt_tokens=1, completion_tokens=1, deployment="d")


def test_plan_uses_large_tier_and_patient_id(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result({"days": [], "meal_week_summary": {}}))

    pipe.generate_weekly_wellness_plan(_req(day_index=2))

    assert len(calls) == 2  # exercise + one meal chunk
    for args, kwargs in calls:
        assert args[0] == "large"
        assert kwargs["feature"] == "wellness_plan" and kwargs["user_id"] == 7
        assert kwargs["response_format"] == {"type": "json_object"}


def test_zero_patient_id_is_metered_as_system(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: seen.append(k["user_id"]) or _result({"days": []}))

    pipe.generate_weekly_wellness_plan(_req(patient_id=0, day_index=0))

    assert seen == [None, None]


def test_unconfigured_raises_environment_error_and_route_returns_503(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    with pytest.raises(EnvironmentError):
        pipe.generate_weekly_wellness_plan(_req())

    with pytest.raises(HTTPException) as ei:
        asyncio.run(wellness_router.generate_plan(_req()))
    assert ei.value.status_code == 503


@pytest.mark.parametrize("exc", [llm.AIQuotaExceeded("cap"), llm.AIUnavailable("down")])
def test_quota_exceeded_propagates_from_generate(monkeypatch, exc):
    monkeypatch.setattr(llm, "is_configured", lambda: True)

    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(llm, "chat", boom)

    with pytest.raises(type(exc)):
        pipe.generate_weekly_wellness_plan(_req())
    with pytest.raises(type(exc)):
        asyncio.run(wellness_router.generate_plan(_req()))


def test_health_reports_ai_configured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    assert wellness_router.health() == {"status": "ok", "ai_configured": True}
