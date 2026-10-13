from unittest.mock import patch

from extraction.services.local_ocr import extract_local_ocr_text


@patch("extraction.services.local_ocr._extract_pdf_image_payload")
@patch("extraction.services.local_ocr._extract_pdf_text")
def test_pdf_uses_fast_text_path_when_enough_text(mock_pdf_text, mock_pdf_image_text):
    mock_pdf_text.return_value = "digital pdf text " * 10

    result = extract_local_ocr_text(b"%PDF", "application/pdf", "eng")

    assert "digital pdf text" in result
    mock_pdf_image_text.assert_not_called()


@patch("extraction.services.local_ocr._extract_pdf_image_payload")
@patch("extraction.services.local_ocr._extract_pdf_text")
def test_pdf_falls_back_to_raster_ocr_when_text_too_short(mock_pdf_text, mock_raster):
    mock_pdf_text.return_value = "too short"
    mock_raster.return_value = {"text": "[page 1]\nscanned text", "meta": {}}

    result = extract_local_ocr_text(b"%PDF", "application/pdf", "eng")

    assert result == "[page 1]\nscanned text"
    mock_raster.assert_called_once_with(b"%PDF", "eng")
