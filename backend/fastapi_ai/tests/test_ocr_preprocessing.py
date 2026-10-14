"""Preprocessing re-encodes images to JPEG, so the mime type sent on must follow the bytes."""

from __future__ import annotations

import asyncio

import cv2
import numpy as np
import pytest

from extraction.services import orchestrator
from extraction.services.preprocessing import optimize_image_for_ocr

JPEG_MAGIC = b"\xff\xd8\xff"


def _encoded(ext: str) -> bytes:
    img = np.full((1200, 1200, 3), 255, np.uint8)
    cv2.putText(img, "Rx Metformin", (50, 600), cv2.FONT_HERSHEY_SIMPLEX, 3, (0, 0, 0), 5)
    ok, buf = cv2.imencode(ext, img)
    assert ok
    return buf.tobytes()


@pytest.mark.parametrize("ext,mime", [(".webp", "image/webp"), (".png", "image/png")])
def test_decodable_images_come_back_as_jpeg(ext, mime):
    data, out_mime = optimize_image_for_ocr(_encoded(ext), mime)

    assert out_mime == "image/jpeg"
    assert data.startswith(JPEG_MAGIC)


def test_pdf_passes_through_unchanged():
    assert optimize_image_for_ocr(b"%PDF-1.4 x", "application/pdf") == (b"%PDF-1.4 x", "application/pdf")


def test_undecodable_image_keeps_original_bytes_and_mime():
    assert optimize_image_for_ocr(b"not an image", "image/webp") == (b"not an image", "image/webp")


@pytest.fixture
def seen(monkeypatch):
    calls = {}

    async def fake_ocr(b, m):
        calls["ocr"] = (b, m)
        return {"text": "", "meta": {}}  # empty text forces the vision path for images

    def fake_vision(b, m, *, user_id=None):
        calls["vision"] = (b, m)
        return {"extracted": {}, "field_evidence": {}}

    async def no_verify(merged, raw, *, user_id=None):
        return merged

    monkeypatch.setattr(orchestrator, "extract_azure_ocr_payload", fake_ocr)
    monkeypatch.setattr(orchestrator, "run_vision_extract", fake_vision)
    monkeypatch.setattr(orchestrator, "verify_and_enrich_medications", no_verify)
    return calls


@pytest.mark.parametrize("ext,mime", [(".webp", "image/webp"), (".png", "image/png")])
def test_azure_and_vision_receive_jpeg_mime_with_jpeg_bytes(seen, ext, mime):
    asyncio.run(orchestrator.extract_document_payload(_encoded(ext), mime))

    for key in ("ocr", "vision"):
        data, sent_mime = seen[key]
        assert sent_mime == "image/jpeg"
        assert data.startswith(JPEG_MAGIC)


def test_pdf_reaches_azure_with_original_type_and_bytes(seen):
    asyncio.run(orchestrator.extract_document_payload(b"%PDF-1.4 x", "application/pdf"))

    assert seen["ocr"] == (b"%PDF-1.4 x", "application/pdf")
    assert "vision" not in seen


def test_undecodable_image_reaches_azure_unchanged(seen):
    asyncio.run(orchestrator.extract_document_payload(b"junk", "image/webp"))

    assert seen["ocr"] == (b"junk", "image/webp")
    assert seen["vision"] == (b"junk", "image/webp")
