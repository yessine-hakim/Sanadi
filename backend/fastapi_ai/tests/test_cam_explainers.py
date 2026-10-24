"""CAM heatmaps for the vision services, on randomly initialised models (no weights needed)."""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
import timm
import torch
import torch.nn as nn
from PIL import Image
from pytorch_grad_cam import HiResCAM
from pytorch_grad_cam.utils.model_targets import ClassifierOutputTarget

from clinic.config_retinopathy import V51_BACKBONE, V51_IN_CHANS, V51_NUM_CLASSES
from clinic.services import thermal_foot_pt_service as thermal
from clinic.services.retinopathy_service import DRBinaryService, _PerLayerHiResCAM
from screening.services import cataract_pt_service as cataract
from screening.services import tongue_pt_service as tongue


def _jpeg(size: int = 300) -> bytes:
    rng = np.random.default_rng(0)
    buf = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (size, size, 3), dtype=np.uint8)).save(buf, "JPEG")
    return buf.getvalue()


def _with_random_model(service, model: nn.Module):
    torch.manual_seed(0)
    service._model = model.eval()
    return service


SERVICES = {
    "tongue": (lambda: _with_random_model(tongue.TonguePtService(), tongue._build_model()), "generate_gradcam"),
    "cataract": (lambda: _with_random_model(cataract.CataractPtService(), cataract._build_model()), "generate_gradcam"),
    "thermal": (lambda: _with_random_model(thermal.ThermalFootPtService(), thermal._build_model()), "generate_gradcam"),
    "dr_v51": (
        lambda: _with_random_model(
            DRBinaryService(),
            timm.create_model(V51_BACKBONE, pretrained=False, num_classes=V51_NUM_CLASSES, in_chans=V51_IN_CHANS),
        ),
        "generate_eigencam",
    ),
}


@pytest.mark.parametrize("name", list(SERVICES))
def test_heatmap_renders_and_leaves_no_hooks_behind(name):
    build, method = SERVICES[name]
    service = build()
    image = _jpeg()

    out = getattr(service, method)(image)
    Image.open(io.BytesIO(base64.b64decode(out["heatmap_base64"]))).verify()

    # Hooks left on the model would copy activations on every later predict, without bound.
    service.predict(image)
    assert not any(m._forward_hooks for m in service._model.modules())


class _TinyNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.a = nn.Sequential(nn.Conv2d(3, 8, 3, padding=1), nn.ReLU())
        self.b = nn.Sequential(nn.Conv2d(8, 16, 3, stride=2, padding=1), nn.ReLU())
        self.c = nn.Sequential(nn.Conv2d(16, 32, 3, stride=2, padding=1), nn.ReLU())
        self.head = nn.Linear(32, 4)

    def forward(self, x):
        return self.head(self.c(self.b(self.a(x))).mean((2, 3)))


@pytest.mark.parametrize("target", [None, 2])
def test_per_layer_hirescam_matches_one_cam_per_layer(target):
    torch.manual_seed(0)
    model = _TinyNet().eval()
    x = torch.randn(1, 3, 32, 32)
    layers = [model.a, model.b, model.c]
    targets = None if target is None else [ClassifierOutputTarget(target)]

    with _PerLayerHiResCAM(model=model, target_layers=layers) as cam:
        joint = cam(input_tensor=x, targets=targets)[0]

    separate = []
    for layer in layers:
        with HiResCAM(model=model, target_layers=[layer]) as cam:
            separate.append(cam(input_tensor=x, targets=targets)[0])

    assert joint.shape == (3, 32, 32)
    np.testing.assert_allclose(joint, np.stack(separate), atol=1e-6)
