"""Text affect: emotion (local transformers classifier with a keyword fallback), language and crisis cues."""
from __future__ import annotations

import logging
from typing import Any

from core.config import settings
from psychology.affect.labels import inference_mode, map_text_label
from psychology.schemas import EmotionLabel

logger = logging.getLogger(__name__)


class TextEmotionModel:
    def __init__(self) -> None:
        self._classifier: Any | None = None

    def use_hf(self) -> bool:
        """Use HF text path (local pipeline and optional Inference API inside `_infer_hf`)."""
        if settings.psychology_text_emotion_use_hf:
            return True
        if inference_mode() == "local":
            return False
        return bool((settings.psychology_hf_api_token or "").strip())

    def infer(self, text: str) -> tuple[EmotionLabel, float, float]:
        """(label, confidence, sentiment)."""
        # Local transformers pipelines can multi‑GB download; Inference API path uses `PSYCHOLOGY_HF_API_TOKEN` / HF_TOKEN only.
        if self.use_hf():
            hf_text = self._infer_hf(text)
            if hf_text is not None:
                return hf_text
        lower = text.lower()
        if any(token in lower for token in ("suicide", "kill myself", "can't continue", "end it")):
            return EmotionLabel.depressed, 0.95, -0.95
        if any(token in lower for token in ("hopeless", "empty", "worthless", "depressed")):
            return EmotionLabel.depressed, 0.85, -0.8
        if any(token in lower for token in ("panic", "anxious", "stressed", "overwhelmed")):
            return EmotionLabel.anxious, 0.8, -0.5
        if any(token in lower for token in ("tired", "angry", "cry", "pressure")):
            return EmotionLabel.distressed, 0.72, -0.45
        return EmotionLabel.neutral, 0.7, 0.2

    def _infer_hf(self, text: str) -> tuple[EmotionLabel, float, float] | None:
        """Local `transformers` pipeline only (`psychology_text_emotion_model`); no HF Inference RPC."""
        mode = inference_mode()
        if mode == "inference_api" and not (settings.psychology_hf_api_token or "").strip():
            logger.warning(
                "psychology text emotion: inference_api mode but HF token missing; skipping text modality.",
            )
            return None
        return self.infer_local(text)

    def infer_local(self, text: str) -> tuple[EmotionLabel, float, float] | None:
        try:
            from transformers import pipeline
        except Exception:
            return None
        try:
            if self._classifier is None:
                model_id = (
                    settings.psychology_text_emotion_model.strip()
                    or "j-hartmann/emotion-english-distilroberta-base"
                )
                self._classifier = pipeline(
                    "text-classification",
                    model=model_id,
                    tokenizer=model_id,
                    top_k=1,
                    truncation=True,
                )
            result = self._classifier(text)
            if not result:
                return None
            first = result[0]
            if isinstance(first, list) and first:
                first = first[0]
            raw_label = str(first.get("label", "neutral"))
            score = float(first.get("score", 0.6))
            mapped = map_text_label(raw_label)
            sentiment = {
                EmotionLabel.happy: 0.6,
                EmotionLabel.neutral: 0.2,
                EmotionLabel.anxious: -0.4,
                EmotionLabel.distressed: -0.55,
                EmotionLabel.depressed: -0.8,
            }[mapped]
            return mapped, max(0.35, min(0.99, score)), sentiment
        except Exception:
            return None


# Tunisian-only words in Arabic script (Gemini transcribes Derja this way).
# shortcut: keyword list, upgrade to a classifier if Derja coverage proves too thin.
_DARIJA_AR_TOKENS = (
    "برشا", "متاعي", "متاعك", "نحب", "باش", "شنوة", "عسلامة", "على سلامة",
    "نجم", "مريقل", "دايخ", "حاسس", "شوية", "ياسر", "توا", "فما", "موش", "ماني",
)


def detect_language(text: str) -> str:
    lower = text.lower()
    darija_tokens = (
        "chnowa",
        "chnowa",
        "barsha",
        "barcha",
        "3andi",
        "3and",
        "mouch",
        "manich",
        "nheb",
        "naamel",
        "brabi",
        "sbeh",
        "labes",
        "wallahi",
        "yesser",
        "bezef",
        "fama",
        "maaneha",
    )
    if any(token in lower for token in darija_tokens):
        return "darija"
    if any(ch in text for ch in ("3", "5", "7", "9")) and any(token in lower for token in ("ani", "enti", "howa", "hiya", "nheb", "3andi", "mouch")):
        return "darija"
    if any(token in text for token in _DARIJA_AR_TOKENS):
        return "darija"
    if any(token in text for token in ("ال", "مرحبا", "أشعر", "انا", "أنت", "كيف")) or any("؀" <= ch <= "ۿ" for ch in text):
        return "ar"
    if any(token in lower for token in ("bonjour", "merci", "salut", "je ", "vous ", "ça", "s'il", "avec")):
        return "fr"
    if any(token in lower for token in ("bonjour", "hello", "مرحبا", "salam")):
        return "mixed"
    return "en"


def crisis_probability(text: str) -> float:
    lower = text.lower()
    hot_words = ("suicide", "kill myself", "end my life", "can't go on", "hurt myself")
    medium_words = ("hopeless", "no point", "worthless", "give up")
    if any(token in lower for token in hot_words):
        return 0.91
    if any(token in lower for token in medium_words):
        return 0.66
    return 0.12
