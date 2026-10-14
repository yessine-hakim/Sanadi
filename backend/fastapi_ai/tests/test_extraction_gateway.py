"""Document extraction goes through the AI gateway (core.llm)."""

from __future__ import annotations

import asyncio
import base64
from types import SimpleNamespace

import pytest

from core import llm
from extraction.services import llm_extract, orchestrator


def _result(text='{"extracted": {"document_type": "prescription"}, "field_evidence": {"a": "b"}}'):
    return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: True)


def test_structured_extract_uses_small_tier_and_returns_parsed_payload(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result())

    out = llm_extract.run_structured_extract("Rx: Metformin", user_id=7)

    assert out == {"extracted": {"document_type": "prescription"}, "field_evidence": {"a": "b"}}
    args, kwargs = calls[0]
    assert args[0] == "small"
    assert kwargs["feature"] == "extraction"
    assert kwargs["user_id"] == 7
    assert kwargs["temperature"] == 0
    assert kwargs["response_format"] == {"type": "json_object"}
    assert "Rx: Metformin" in args[1][-1]["content"]


def test_structured_extract_truncates_long_text(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(a) or _result())

    llm_extract.run_structured_extract("x" * 20000)

    assert "[... truncated ...]" in calls[0][1][-1]["content"]


def test_vision_extract_passes_data_uri_in_images(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append((a, k)) or _result())

    out = llm_extract.run_vision_extract(b"img", "image/png", user_id=3)

    args, kwargs = calls[0]
    assert kwargs["images"] == ["data:image/png;base64," + base64.b64encode(b"img").decode()]
    assert args[0] == "small" and kwargs["feature"] == "extraction" and kwargs["user_id"] == 3
    assert out["method"] == "vision"
    assert out["extracted"] == {"document_type": "prescription"}


def test_ai_unavailable_returns_empty_extraction(monkeypatch):
    def boom(*a, **k):
        raise llm.AIUnavailable("down")

    monkeypatch.setattr(llm, "chat", boom)

    empty = {"extracted": {}, "field_evidence": {}}
    assert llm_extract.run_structured_extract("t") == empty
    assert llm_extract.run_vision_extract(b"i", "image/png")["extracted"] == {}


def test_unconfigured_raises_runtime_error(monkeypatch):
    monkeypatch.setattr(llm, "is_configured", lambda: False)

    with pytest.raises(RuntimeError, match="LLM gateway is not configured"):
        llm_extract.run_structured_extract("t")
    with pytest.raises(RuntimeError, match="LLM gateway is not configured"):
        llm_extract.run_vision_extract(b"i", "image/png")


def _stub_ocr(monkeypatch):
    monkeypatch.setattr(orchestrator, "optimize_image_for_ocr", lambda b, m: (b, m))

    async def fake_ocr(b, m):
        return {"text": "Rx: Metformin", "meta": {}}

    monkeypatch.setattr(orchestrator, "extract_azure_ocr_payload", fake_ocr)


def test_quota_exceeded_propagates_from_extract_document_payload(monkeypatch):
    _stub_ocr(monkeypatch)

    def over(*a, **k):
        raise llm.AIQuotaExceeded("cap")

    monkeypatch.setattr(llm, "chat", over)

    with pytest.raises(llm.AIQuotaExceeded):
        asyncio.run(orchestrator.extract_document_payload(b"x", "text/plain", user_id=1))


def test_azure_unavailable_propagates_from_extract_document_payload(monkeypatch):
    monkeypatch.setattr(orchestrator, "optimize_image_for_ocr", lambda b, m: (b, m))

    async def down(b, m):
        raise llm.AIUnavailable("azure down")

    monkeypatch.setattr(orchestrator, "extract_azure_ocr_payload", down)

    with pytest.raises(llm.AIUnavailable):
        asyncio.run(orchestrator.extract_document_payload(b"x", "image/png", user_id=1))


def test_user_id_is_forwarded_to_the_extractor(monkeypatch):
    _stub_ocr(monkeypatch)
    seen = {}

    def fake(text, *, user_id=None):
        seen["user_id"] = user_id
        return {"extracted": {}, "field_evidence": {}}

    async def no_verify(merged, raw, *, user_id=None):
        seen["verify_user_id"] = user_id
        return merged

    monkeypatch.setattr(orchestrator, "run_structured_extract", fake)
    monkeypatch.setattr(orchestrator, "verify_and_enrich_medications", no_verify)

    asyncio.run(orchestrator.extract_document_payload(b"x", "text/plain", user_id=42))

    assert seen["user_id"] == 42
    assert seen["verify_user_id"] == 42
