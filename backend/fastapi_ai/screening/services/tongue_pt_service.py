from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import Lock

import numpy as np
import torch
import torch.nn as nn
from PIL import Image, UnidentifiedImageError
from pytorch_grad_cam import GradCAM
from pytorch_grad_cam.utils.model_targets import ClassifierOutputTarget
from torchvision import models as tv_models

from screening.config import (
    CLASS_LABELS,
    DEFAULT_THRESHOLD,
    INPUT_SIZE,
    MODEL_NAME,
    MODEL_VERSION,
    NORM_MEAN,
    NORM_STD,
    PT_MODEL_PATH,
)


def _sigmoid(value: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-value))


def _resolve_checkpoint_state_dict(checkpoint: dict | torch.Tensor) -> dict:
    if not isinstance(checkpoint, dict):
        raise ValueError("Unsupported checkpoint format: expected dict-like state_dict.")
    if "state_dict" in checkpoint and isinstance(checkpoint["state_dict"], dict):
        return checkpoint["state_dict"]
    if "model_state_dict" in checkpoint and isinstance(checkpoint["model_state_dict"], dict):
        return checkpoint["model_state_dict"]
    return checkpoint


def _circular_mask_tensor(image_tensor: np.ndarray) -> np.ndarray:
    _, height, width = image_tensor.shape
    y = np.linspace(-1, 1, height, dtype=np.float32)
    x = np.linspace(-1, 1, width, dtype=np.float32)
    grid_y, grid_x = np.meshgrid(y, x, indexing="ij")
    dist = np.sqrt(grid_x**2 + grid_y**2)
    mask = 1.0 - np.clip((dist - 0.85) / 0.1, 0, 1)
    return image_tensor * mask[np.newaxis, :, :]


def _build_model() -> nn.Module:
    # Empty backbone: trained weights come entirely from PT_MODEL_PATH (no ImageNet pull).
    model = tv_models.resnet50(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.4), nn.Linear(2048, 1))
    return model


def _to_base64_jpeg(image_np: np.ndarray) -> str:
    image_uint8 = np.clip(image_np * 255.0, 0, 255).astype(np.uint8)
    image = Image.fromarray(image_uint8)
    buffer = BytesIO()
    image.save(buffer, format="JPEG")
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


@dataclass
class TongueInferenceResult:
    logit: float
    probability: float
    prediction_index: int
    prediction_label: str
    threshold_used: float
    model_name: str = MODEL_NAME
    model_version: str = MODEL_VERSION


class TonguePtService:
    def __init__(self, model_path: Path = PT_MODEL_PATH, threshold: float = DEFAULT_THRESHOLD):
        self.model_path = model_path
        self.threshold = threshold
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self._model: nn.Module | None = None
        self._load_lock = Lock()
        # GradCAM hooks + autograd are not thread-safe; routes now run in worker threads.
        self._inference_lock = Lock()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            if not self.model_path.exists():
                raise FileNotFoundError(
                    "PyTorch checkpoint not found at "
                    f"{self.model_path.as_posix()}."
                )

            model = _build_model().to(self.device)
            checkpoint = torch.load(self.model_path, map_location=self.device)
            state_dict = _resolve_checkpoint_state_dict(checkpoint)
            model.load_state_dict(state_dict, strict=True)
            model.eval()
            self._model = model

    def preprocess_image_bytes(self, image_bytes: bytes) -> tuple[torch.Tensor, np.ndarray]:
        try:
            image = Image.open(BytesIO(image_bytes)).convert("RGB")
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            # OSError: truncated or corrupt file (e.g. an interrupted phone upload).
            raise ValueError("Uploaded file is not a valid image.") from exc

        image = image.resize((INPUT_SIZE, INPUT_SIZE), Image.Resampling.BICUBIC)
        rgb_np = np.asarray(image, dtype=np.float32) / 255.0
        image_chw = np.transpose(rgb_np.copy(), (2, 0, 1))

        mean = np.asarray(NORM_MEAN, dtype=np.float32)[:, np.newaxis, np.newaxis]
        std = np.asarray(NORM_STD, dtype=np.float32)[:, np.newaxis, np.newaxis]
        image_chw = (image_chw - mean) / std
        image_chw = _circular_mask_tensor(image_chw)

        batch = np.expand_dims(image_chw.astype(np.float32), axis=0)
        input_tensor = torch.from_numpy(batch).to(self.device)
        return input_tensor, rgb_np

    def predict(self, image_bytes: bytes) -> TongueInferenceResult:
        self.ensure_loaded()
        assert self._model is not None

        input_tensor, _ = self.preprocess_image_bytes(image_bytes)
        with self._inference_lock, torch.inference_mode():
            logits = self._model(input_tensor).detach().cpu().numpy().reshape(-1)

        logit = float(logits[0])
        probability = float(_sigmoid(np.asarray([logit]))[0])
        prediction_idx = 1 if probability >= self.threshold else 0

        return TongueInferenceResult(
            logit=logit,
            probability=probability,
            prediction_index=prediction_idx,
            prediction_label=CLASS_LABELS[prediction_idx],
            threshold_used=self.threshold,
        )

    def generate_gradcam(self, image_bytes: bytes) -> dict:
        self.ensure_loaded()
        assert self._model is not None

        input_tensor, rgb_np = self.preprocess_image_bytes(image_bytes)
        with self._inference_lock, torch.inference_mode():
            logits = self._model(input_tensor).detach().cpu().numpy().reshape(-1)

        probability = float(_sigmoid(logits)[0])
        prediction_index = 1 if probability >= self.threshold else 0
        prediction_label = CLASS_LABELS[prediction_index]

        # CAM per call: its hooks stay on the model, and left there they copy activations on every predict.
        # Single-logit head: target 0 is the diabetes logit.
        with self._inference_lock, GradCAM(model=self._model, target_layers=[self._model.layer4[-1]]) as cam:
            grayscale_cam = cam(input_tensor=input_tensor, targets=[ClassifierOutputTarget(0)])[0]
        heat = np.clip(grayscale_cam, 0.0, 1.0)

        heat_rgb = np.stack(
            [heat, np.clip(heat * 0.6 + 0.2, 0, 1), np.clip(1.0 - heat, 0, 1)],
            axis=-1,
        )
        overlay = np.clip(rgb_np * 0.55 + heat_rgb * 0.45, 0.0, 1.0)

        return {
            "heatmap_base64": _to_base64_jpeg(overlay),
            "prediction_label": prediction_label,
            "probability": probability,
        }
