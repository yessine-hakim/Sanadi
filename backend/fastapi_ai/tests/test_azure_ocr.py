"""Azure Document Intelligence is the only OCR engine: failures must raise, not return empty text."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from core import llm
from core.config import settings
from extraction.services import azure_ocr


class FakeClient:
    calls: list[dict] = []
    result = SimpleNamespace(pages=[SimpleNamespace(lines=[SimpleNamespace(content="Rx", confidence=0.9)])])

    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def begin_analyze_document(self, model, *, body, content_type):
        FakeClient.calls.append({"model": model, "body": body, "content_type": content_type})
        result = FakeClient.result

        async def get():
            return result

        return SimpleNamespace(result=get)


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    FakeClient.calls = []
    FakeClient.result = SimpleNamespace(pages=[SimpleNamespace(lines=[SimpleNamespace(content="Rx", confidence=0.9)])])
    monkeypatch.setattr(settings, "azure_document_intelligence_endpoint", "https://x.example")
    monkeypatch.setattr(settings, "azure_document_intelligence_key", "k")
    monkeypatch.setattr(azure_ocr, "DocumentIntelligenceClient", FakeClient)


def test_missing_credentials_raises_ai_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "azure_document_intelligence_endpoint", "")
    monkeypatch.setattr(settings, "azure_document_intelligence_key", "")

    with pytest.raises(llm.AIUnavailable):
        asyncio.run(azure_ocr.extract_azure_ocr_payload(b"x", "image/png"))


def test_sdk_failure_raises_ai_unavailable(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("secret-key-leak")

    monkeypatch.setattr(azure_ocr, "DocumentIntelligenceClient", boom)

    with pytest.raises(llm.AIUnavailable) as err:
        asyncio.run(azure_ocr.extract_azure_ocr_payload(b"x", "image/png"))
    assert "secret-key-leak" not in str(err.value)


def test_pdf_bytes_and_content_type_reach_azure():
    asyncio.run(azure_ocr.extract_azure_ocr_payload(b"%PDF-1.4 bytes", "application/pdf"))

    assert FakeClient.calls == [
        {"model": "prebuilt-layout", "body": b"%PDF-1.4 bytes", "content_type": "application/pdf"}
    ]


def test_empty_page_is_not_an_error():
    FakeClient.result = SimpleNamespace(pages=[SimpleNamespace(lines=[])])

    payload = asyncio.run(azure_ocr.extract_azure_ocr_payload(b"x", "image/png"))

    assert payload["text"] == ""
    assert payload["meta"]["note"] == "Azure extracted no text"
