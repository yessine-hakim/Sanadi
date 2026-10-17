"""Speech emotion: emotion2vec (ModelScope) locally, or an HF audio classifier via the Inference API."""
from __future__ import annotations

import logging
import tempfile
from typing import Any

from core.config import settings
from psychology.affect.labels import (
    allow_local_inference_fallback,
    inference_mode,
    map_speech_label,
    safe_b64decode,
)
from psychology.hf_emotion_inference import classify_audio
from psychology.schemas import EmotionLabel

logger = logging.getLogger(__name__)


class SpeechEmotionModel:
    def __init__(self) -> None:
        self._emotion2vec_infer: Any | None = None

    def infer(self, audio_base64: str) -> tuple[EmotionLabel, float] | None:
        wav_bytes = safe_b64decode(audio_base64)
        if wav_bytes is None:
            return None
        mode = inference_mode()
        token = (settings.psychology_hf_api_token or "").strip()
        hf_audio_model = (settings.psychology_speech_emotion_hf_model or "").strip()
        if mode == "inference_api" and not token:
            logger.warning("psychology speech emotion: inference_api mode but HF token missing")
            return None
        if mode == "inference_api" and not hf_audio_model:
            logger.warning(
                "psychology speech emotion: PSYCHOLOGY_SPEECH_EMOTION_HF_MODEL is empty under inference_api; "
                "trying local emotion2vec (ModelScope). Set a HF `audio_classification` repo id to force API-only speech."
            )
            return self._infer_local(wav_bytes)
        if (
            settings.psychology_speech_emotion_use_hf_inference
            and mode != "local"
            and token
            and hf_audio_model
        ):
            api_out = self._infer_hf_api(wav_bytes)
            if api_out is not None:
                return api_out
            if mode == "inference_api":
                return None
        if (
            mode == "local"
            or allow_local_inference_fallback()
            or (mode == "inference_api" and not settings.psychology_speech_emotion_use_hf_inference)
        ):
            local_out = self._infer_local(wav_bytes)
            if local_out is not None:
                return local_out
        return None

    def _infer_hf_api(self, wav_bytes: bytes) -> tuple[EmotionLabel, float] | None:
        hf_audio_model = (settings.psychology_speech_emotion_hf_model or "").strip()
        if not hf_audio_model:
            return None
        token = (settings.psychology_hf_api_token or "").strip()
        out = classify_audio(token, hf_audio_model, wav_bytes, settings.psychology_hf_inference_timeout_s)
        if out is None:
            return None
        raw_label, confidence = out
        mapped = map_speech_label(raw_label)
        return mapped, max(0.35, min(0.99, float(confidence)))

    def _infer_local(self, wav_bytes: bytes) -> tuple[EmotionLabel, float] | None:
        try:
            from modelscope.pipelines import pipeline as ms_pipeline
            from modelscope.utils.constant import Tasks
        except Exception:
            return None
        try:
            if self._emotion2vec_infer is None:
                model_id = settings.psychology_speech_emotion_model.strip() or "iic/emotion2vec_plus_large"
                self._emotion2vec_infer = ms_pipeline(task=Tasks.emotion_recognition, model=model_id)
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
                tmp.write(wav_bytes)
                tmp.flush()
                raw = self._emotion2vec_infer(tmp.name, granularity="utterance", extract_embedding=False)
            raw_label, confidence = extract_emotion2vec_result(raw)
            mapped = map_speech_label(raw_label)
            return mapped, max(0.35, min(0.99, confidence))
        except Exception:
            return None


def extract_emotion2vec_result(raw: Any) -> tuple[str, float]:
    best_label = "neutral"
    best_score = 0.6

    def visit(node: Any) -> None:
        nonlocal best_label, best_score
        if isinstance(node, dict):
            lbl = node.get("label") or node.get("emotion") or node.get("text")
            scr = node.get("score") or node.get("confidence") or node.get("prob")
            if isinstance(lbl, str):
                score_val = float(scr) if isinstance(scr, (int, float)) else 0.6
                if score_val >= best_score:
                    best_label = lbl
                    best_score = score_val
            for v in node.values():
                visit(v)
            return
        if isinstance(node, list):
            for item in node:
                visit(item)

    visit(raw)
    return best_label, best_score
