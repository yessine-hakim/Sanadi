"""Shared label maths and decoding for the face, voice and text affect models."""
from __future__ import annotations

import base64
import binascii

from core.config import settings
from psychology.schemas import EmotionLabel


def inference_mode() -> str:
    m = (settings.psychology_emotion_inference_mode or "auto").strip().lower()
    return m if m in {"auto", "inference_api", "local"} else "auto"


def allow_local_inference_fallback() -> bool:
    return inference_mode() == "auto"


def safe_b64decode(raw: str) -> bytes | None:
    try:
        payload = raw.split(",", 1)[1] if "," in raw else raw
        return base64.b64decode(payload, validate=False)
    except (ValueError, binascii.Error):
        return None


def emotion_distribution(label: EmotionLabel, confidence: float) -> list[float]:
    base = [0.2, 0.2, 0.2, 0.2, 0.2]
    idx = {
        EmotionLabel.neutral: 0,
        EmotionLabel.happy: 1,
        EmotionLabel.anxious: 2,
        EmotionLabel.distressed: 3,
        EmotionLabel.depressed: 4,
    }[label]
    base[idx] = min(0.9, max(0.35, confidence))
    rest = (1.0 - base[idx]) / 4.0
    for i in range(5):
        if i != idx:
            base[i] = rest
    return base


def label_to_distress(label: EmotionLabel) -> float:
    return {
        EmotionLabel.neutral: 0.2,
        EmotionLabel.happy: 0.08,
        EmotionLabel.anxious: 0.47,
        EmotionLabel.distressed: 0.7,
        EmotionLabel.depressed: 0.9,
    }[label]


def score_to_label(score: float) -> EmotionLabel:
    if score <= 0.17:
        return EmotionLabel.happy
    if score >= 0.8:
        return EmotionLabel.depressed
    if score >= 0.6:
        return EmotionLabel.distressed
    if score >= 0.35:
        return EmotionLabel.anxious
    return EmotionLabel.neutral


def map_face_label(label: str) -> EmotionLabel:
    lower = label.lower()
    if "happy" in lower or "joy" in lower:
        return EmotionLabel.happy
    if "neutral" in lower or "calm" in lower:
        return EmotionLabel.neutral
    if "sad" in lower or "depress" in lower:
        return EmotionLabel.depressed
    if "fear" in lower or "anx" in lower or "surprise" in lower:
        return EmotionLabel.anxious
    if "ang" in lower or "disgust" in lower or "frustrat" in lower:
        return EmotionLabel.distressed
    return EmotionLabel.neutral


def map_speech_label(label: str) -> EmotionLabel:
    lower = label.lower()
    if "happy" in lower or "joy" in lower or "excit" in lower:
        return EmotionLabel.happy
    if "neutral" in lower or "calm" in lower:
        return EmotionLabel.neutral
    if "sad" in lower or "depress" in lower:
        return EmotionLabel.depressed
    if "fear" in lower or "anx" in lower:
        return EmotionLabel.anxious
    if "ang" in lower or "frustrat" in lower or "disgust" in lower:
        return EmotionLabel.distressed
    return EmotionLabel.anxious


def map_text_label(label: str) -> EmotionLabel:
    lower = label.lower()
    if "joy" in lower or "happy" in lower or "optim" in lower:
        return EmotionLabel.happy
    if "neutral" in lower:
        return EmotionLabel.neutral
    if "sad" in lower or "depress" in lower:
        return EmotionLabel.depressed
    if "fear" in lower or "worry" in lower or "anx" in lower:
        return EmotionLabel.anxious
    if "anger" in lower or "angry" in lower or "stress" in lower or "distress" in lower:
        return EmotionLabel.distressed
    return EmotionLabel.neutral
