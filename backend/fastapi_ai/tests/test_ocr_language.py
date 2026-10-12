import sys
import types
from io import BytesIO

import pytest
from PIL import Image

from core.config import settings
from extraction.services import local_ocr


@pytest.fixture
def tesseract_calls(monkeypatch):
    calls = []
    stub = types.SimpleNamespace(
        image_to_string=lambda image, lang=None, config=None: calls.append(lang) or "x" * 40,
        image_to_data=lambda image, lang=None, config=None, output_type=None: {"conf": ["90"]},
        Output=types.SimpleNamespace(DICT="dict"),
    )
    monkeypatch.setitem(sys.modules, "pytesseract", stub)
    return calls


def _png() -> bytes:
    out = BytesIO()
    Image.new("RGB", (50, 50), "white").save(out, format="PNG")
    return out.getvalue()


def test_local_ocr_default_language_comes_from_settings(tesseract_calls):
    assert settings.ocr_language == "eng+fra+ara"
    local_ocr.extract_local_ocr_payload(_png(), "image/png")
    local_ocr.extract_local_ocr_text(_png(), "image/png")
    assert tesseract_calls == ["eng+fra+ara", "eng+fra+ara"]


def test_local_ocr_default_follows_runtime_setting_change(tesseract_calls, monkeypatch):
    monkeypatch.setattr(settings, "ocr_language", "fra")
    local_ocr.extract_local_ocr_payload(_png(), "image/png")
    assert tesseract_calls == ["fra"]


def test_local_ocr_explicit_language_is_honored(tesseract_calls):
    local_ocr.extract_local_ocr_payload(_png(), "image/png", "eng")
    assert tesseract_calls == ["eng"]


def test_pdf_raster_fallback_forwards_resolved_language(monkeypatch):
    seen = []
    monkeypatch.setitem(
        sys.modules,
        "pdf2image",
        types.SimpleNamespace(convert_from_bytes=lambda *a, **k: [Image.new("RGB", (10, 10))]),
    )
    monkeypatch.setattr(
        local_ocr,
        "_extract_image_payload",
        lambda data, language: seen.append(language) or {"text": "x" * 40, "meta": {}},
    )
    payload = local_ocr.extract_local_ocr_payload(b"%PDF", "application/pdf")
    assert payload["meta"]["source"] == "pdf_raster"
    assert seen == ["eng+fra+ara"]
