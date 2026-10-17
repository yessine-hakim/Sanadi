"""Face emotion: ViT image classifier, via the HF Inference API when enabled, else local weights."""
from __future__ import annotations

import logging
from io import BytesIO
from typing import Any

from PIL import Image

from core.config import settings
from psychology.affect.labels import inference_mode, map_face_label, safe_b64decode
from psychology.hf_emotion_inference import classify_image
from psychology.schemas import EmotionLabel

logger = logging.getLogger(__name__)

DEFAULT_FACE_MODEL = "mo-thecreator/vit-Facial-Expression-Recognition"


class FaceEmotionModel:
    def __init__(self) -> None:
        self._bundle: tuple[Any, Any] | None = None

    def infer(self, frame_base64: str) -> tuple[EmotionLabel, float] | None:
        image_bytes = safe_b64decode(frame_base64)
        if image_bytes is None:
            return None
        mode = inference_mode()
        token = (settings.psychology_hf_api_token or "").strip()
        use_hf_face = settings.psychology_face_emotion_use_hf_inference

        if mode == "inference_api" and use_hf_face and not token:
            logger.warning("psychology face emotion: inference_api + HF face API enabled but HF token missing")
            return None

        if use_hf_face and mode != "local" and token:
            api_out = self._infer_hf_api(image_bytes)
            if api_out is not None:
                return api_out
            if mode == "inference_api":
                return None

        # Default / non–API-exclusive: always local ViT (weights warmed at startup in `lifespan`).
        return self.infer_local(image_bytes)

    def _infer_hf_api(self, image_bytes: bytes) -> tuple[EmotionLabel, float] | None:
        token = (settings.psychology_hf_api_token or "").strip()
        model_id = settings.psychology_face_emotion_model.strip() or DEFAULT_FACE_MODEL
        out = classify_image(token, model_id, image_bytes, settings.psychology_hf_image_inference_timeout_s)
        if out is None:
            return None
        raw_label, score = out
        mapped = map_face_label(raw_label)
        return mapped, max(0.4, min(0.99, float(score)))

    def infer_local(self, image_bytes: bytes) -> tuple[EmotionLabel, float] | None:
        try:
            from transformers import AutoImageProcessor, AutoModelForImageClassification
            import torch
        except Exception:
            return None
        try:
            if self._bundle is None:
                model_id = settings.psychology_face_emotion_model.strip() or DEFAULT_FACE_MODEL
                processor = AutoImageProcessor.from_pretrained(model_id)
                model = AutoModelForImageClassification.from_pretrained(model_id)
                model.eval()
                self._bundle = (processor, model)
            processor, model = self._bundle
            image = Image.open(BytesIO(image_bytes)).convert("RGB")
            with torch.no_grad():
                inputs = processor(images=image, return_tensors="pt")
                logits = model(**inputs).logits
                probs = torch.nn.functional.softmax(logits, dim=-1)
                conf, idx = torch.max(probs, dim=-1)
            raw_label = str(model.config.id2label.get(int(idx.item()), "neutral"))
            mapped = map_face_label(raw_label)
            confidence = float(conf.item())
            return mapped, max(0.4, min(0.99, confidence))
        except Exception:
            return None

    def warm_if_needed(self) -> None:
        """Prefetch local ViT weights only when we are not relying on HF face Inference (offline / no token)."""
        mode = inference_mode()
        token = (settings.psychology_hf_api_token or "").strip()
        if settings.psychology_face_emotion_use_hf_inference and mode != "local" and token:
            return
        buf = BytesIO()
        Image.new("RGB", (96, 96), color=(120, 120, 118)).save(buf, format="JPEG", quality=85)
        self.infer_local(buf.getvalue())
