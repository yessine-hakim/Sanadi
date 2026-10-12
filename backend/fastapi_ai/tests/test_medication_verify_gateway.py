"""Medication tie-break and OCR-correction calls go through the AI gateway (core.llm)."""

from __future__ import annotations

import asyncio

import pytest

from core import llm
from extraction.services import medication_verify as mv
from extraction.services.medication_verify import RxNormCandidate


def _result(text):
    return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")


@pytest.fixture
def calls(monkeypatch):
    recorded = []

    async def fake_achat(*a, **k):
        recorded.append((a, k))
        return _result('{"rxcui": "123", "reason": "ok", "suggestions": []}')

    monkeypatch.setattr(llm, "achat", fake_achat)
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    return recorded


def _cand():
    return RxNormCandidate(rxcui="123", score=90, rank=1, name="Metformin 500 MG")


def test_tiebreak_uses_small_tier_and_parses_json(calls):
    out = asyncio.run(
        mv.groq_tiebreak_medication(medication_name="Metf0rmin", raw_ocr_text="Rx Metf0rmin", candidates=[_cand()])
    )

    assert out["rxcui"] == "123"
    args, kwargs = calls[0]
    assert args[0] == "small"
    assert kwargs["feature"] == "medication_tiebreak"
    assert kwargs["temperature"] == 0
    assert kwargs["response_format"] == {"type": "json_object"}
    assert "Metf0rmin" in args[1][-1]["content"]


def test_suggest_corrections_uses_small_tier_and_parses_json(calls):
    out = asyncio.run(mv.groq_suggest_ocr_corrections(medication_name="Metf0rmin", raw_ocr_text="Rx Metf0rmin"))

    assert out["suggestions"] == []
    args, kwargs = calls[0]
    assert args[0] == "small"
    assert kwargs["feature"] == "medication_ocr_correction"
    assert kwargs["temperature"] == 0
    assert kwargs["response_format"] == {"type": "json_object"}


def test_user_id_is_forwarded(calls):
    asyncio.run(
        mv.groq_tiebreak_medication(medication_name="m", raw_ocr_text="t", candidates=[_cand()], user_id=7)
    )
    asyncio.run(mv.groq_suggest_ocr_corrections(medication_name="m", raw_ocr_text="t", user_id=8))

    assert [k["user_id"] for _, k in calls] == [7, 8]


def test_unconfigured_gateway_raises_runtime_error(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)
    with pytest.raises(RuntimeError):
        asyncio.run(mv.groq_suggest_ocr_corrections(medication_name="m", raw_ocr_text="t"))


def test_verify_and_enrich_threads_user_id(monkeypatch):
    seen = []

    async def fake_entry(med, *, raw_ocr_text, cache=None, user_id=None):
        seen.append(user_id)
        return {**med, "verification": {"rxcui": None}}

    monkeypatch.setattr(mv, "verify_medication_entry", fake_entry)
    merged = {"document_type": "prescription", "medications": [{"name": "a"}]}

    asyncio.run(mv.verify_and_enrich_medications(merged, "txt", user_id=5))

    assert seen == [5]
