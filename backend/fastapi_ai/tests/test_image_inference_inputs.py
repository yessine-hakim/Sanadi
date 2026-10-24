"""Upload handling and DFU unit conversion for the vision services (no weights needed)."""

from __future__ import annotations

import io
import math

import numpy as np
import pytest
import torch
from fastapi import HTTPException
from PIL import Image

from clinic.DFUSegmentation import DFUSegmenter
from clinic.router import _lesion_metrics, _resolve_dfu_mm_per_pixel
from clinic.services.thermal_foot_pt_service import ThermalFootPtService
from screening.services.cataract_pt_service import CataractPtService
from screening.services.tongue_pt_service import TonguePtService


def _jpeg(width: int, height: int) -> bytes:
    rng = np.random.default_rng(0)
    buf = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (height, width, 3), dtype=np.uint8)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "preprocess",
    [
        lambda b: TonguePtService().preprocess_image_bytes(b),
        lambda b: ThermalFootPtService().preprocess_image_bytes(b),
        lambda b: CataractPtService().preprocess_image_bytes(b),
        lambda b: DFUSegmenter()._preprocess(b),
    ],
    ids=["tongue", "thermal", "cataract", "dfu"],
)
def test_truncated_upload_is_invalid_image_not_500(preprocess):
    data = _jpeg(600, 600)
    with pytest.raises(ValueError, match="not a valid image"):
        preprocess(data[: len(data) // 2])


def test_manual_mm_per_pixel_accepted():
    assert _resolve_dfu_mm_per_pixel(b"", mm_per_pixel_auto=False, mm_per_pixel=0.2) == 0.2


@pytest.mark.parametrize("bad", [0.0, -1.0, math.inf, math.nan])
def test_manual_mm_per_pixel_rejects_non_positive_or_non_finite(bad):
    with pytest.raises(HTTPException) as exc:
        _resolve_dfu_mm_per_pixel(b"", mm_per_pixel_auto=False, mm_per_pixel=bad)
    assert exc.value.status_code == 400


def test_dfu_area_mm2_uses_source_image_scale():
    # A model that marks every pixel as ulcer: the lesion is the whole photo.
    segmenter = DFUSegmenter()
    segmenter.ensure_loaded = lambda: None
    segmenter._model = lambda x: torch.full((1, 1, segmenter.input_size, segmenter.input_size), 10.0)
    width, height, mm_px = 1024, 512, 0.25

    prediction = segmenter.predict(_jpeg(width, height), threshold=0.5)
    metrics = _lesion_metrics(prediction, mm_px)

    assert metrics["ulcer_area_mm2"] == pytest.approx(width * height * mm_px**2)
    assert metrics["bbox_width_mm"] == pytest.approx(width * mm_px)
    assert metrics["bbox_height_mm"] == pytest.approx(height * mm_px)
