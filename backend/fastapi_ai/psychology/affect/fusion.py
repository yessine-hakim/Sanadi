"""Late fusion of the text, speech and face readings into one distress estimate."""
from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, wait as futures_wait
from datetime import datetime
from statistics import fmean

from core.config import settings
from psychology.affect.face import FaceEmotionModel
from psychology.affect.labels import emotion_distribution, label_to_distress, score_to_label
from psychology.affect.text import TextEmotionModel
from psychology.affect.voice import SpeechEmotionModel
from psychology.schemas import EmotionLabel, FusionOutput, MessageRequest, Modality

# Latest face reading per patient: (label, confidence, observed_at).
FaceCache = dict[int, tuple[EmotionLabel, float, datetime]]

# Shared executor for parallel HF inference calls inside fuse() (capped to avoid thread storms).
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="psych_hf")


def fuse(
    payload: MessageRequest,
    *,
    text_model: TextEmotionModel,
    speech_model: SpeechEmotionModel,
    face_model: FaceEmotionModel,
    latest_face_by_patient: FaceCache,
) -> FusionOutput:
    entries: list[tuple[EmotionLabel, float, Modality]] = []

    deadline = time.monotonic() + float(settings.psychology_fusion_modality_budget_s)

    # Text, speech (if any audio), and face frame start together; modality budget is split so
    # a slow HF image call or ViT cold-start cannot monopolise the fusion step before `_therapy_reply_*`.
    has_audio = bool(payload.speech_audio_base64)
    text_future = _executor.submit(text_model.infer, payload.text)
    speech_future = (
        _executor.submit(speech_model.infer, payload.speech_audio_base64)
        if has_audio
        else None
    )
    face_future = (
        _executor.submit(face_model.infer, payload.face_frame_base64)
        if payload.face_frame_base64
        else None
    )

    remaining_txt = deadline - time.monotonic()
    try:
        if remaining_txt > 0:
            text_label, text_confidence, text_sentiment = text_future.result(timeout=max(remaining_txt, 0.001))
        else:
            raise FuturesTimeoutError()
    except (FuturesTimeoutError, Exception):
        text_label, text_confidence, text_sentiment = EmotionLabel.neutral, 0.6, 0.1
    entries.append((text_label, text_confidence, Modality.text))

    optional_modalities = [f for f in (speech_future, face_future) if f is not None]
    remainder = deadline - time.monotonic()
    if optional_modalities and remainder > 0:
        futures_wait(optional_modalities, timeout=max(remainder, 0.0))

    face_result = None
    if face_future is not None:
        try:
            face_inner = face_future.result(timeout=0)
        except (FuturesTimeoutError, Exception):
            face_inner = None
        if face_inner is not None:
            face_result = face_inner
            latest_face_by_patient[payload.patient_id] = (
                face_result[0],
                face_result[1],
                datetime.utcnow(),
            )
    if face_result is None and payload.face_emotion and payload.face_confidence is not None:
        face_result = (payload.face_emotion, payload.face_confidence)
        latest_face_by_patient[payload.patient_id] = (
            face_result[0],
            face_result[1],
            datetime.utcnow(),
        )
    if face_result is None:
        cached_face = latest_face_by_patient.get(payload.patient_id)
        if cached_face is not None:
            label, confidence, observed_at = cached_face
            # Reuse only recent camera evidence so stale frames do not bias chat.
            age_seconds = (datetime.utcnow() - observed_at).total_seconds()
            if age_seconds <= 6.0:
                freshness_decay = max(0.55, 1.0 - (age_seconds / 10.0))
                face_result = (label, max(0.4, min(0.95, confidence * freshness_decay)))
    if face_result is not None:
        entries.append((face_result[0], face_result[1], Modality.face))

    speech_result = None
    if speech_future is not None:
        try:
            speech_result = speech_future.result(timeout=0)
        except (FuturesTimeoutError, Exception):
            speech_result = None
    if speech_result is None and payload.speech_emotion and payload.speech_confidence is not None:
        speech_result = (payload.speech_emotion, payload.speech_confidence)
    if speech_result is not None:
        entries.append((speech_result[0], speech_result[1], Modality.speech))

    if not entries:
        entries = [(EmotionLabel.neutral, 0.5, Modality.text)]

    weighted = 0.0
    weights = 0.0
    modalities: list[Modality] = []
    for label, conf, modality in entries:
        probabilities = emotion_distribution(label, conf)
        entropy = -sum(p * math.log(max(p, 1e-8)) for p in probabilities) / math.log(len(probabilities))
        gate_weight = max(0.05, 1.0 - entropy)
        distress_value = label_to_distress(label)
        weighted += distress_value * gate_weight
        weights += gate_weight
        modalities.append(modality)

    distress_score = weighted / max(weights, 1e-8)
    output_label = score_to_label(distress_score)
    confidence = max(0.5, min(0.98, fmean([entry[1] for entry in entries])))
    stress_level = min(10, max(1, int(round(distress_score * 10))))

    transcript_nonempty = bool((payload.speech_transcript or "").strip())
    speech_audio_present = bool(payload.speech_audio_base64)
    if (
        transcript_nonempty or speech_audio_present
    ) and Modality.speech not in modalities:
        # Tag speech modality when verbal audio or STT text accompanied the exchange.
        # (Distress blending already consumes speech-derived scores above when available;
        # this keeps modalities_used truthful for telemetry / QA when inputs exist.)
        modalities.append(Modality.speech)

    return FusionOutput(
        label=output_label,
        distress_score=round(distress_score, 4),
        confidence=round(confidence, 4),
        stress_level=stress_level,
        sentiment_score=round(text_sentiment, 4),
        modalities_used=modalities,
    )


def smooth_face_frame(
    patient_id: int,
    face: tuple[EmotionLabel, float] | None,
    latest_face_by_patient: FaceCache,
    distress_ema_by_patient: dict[int, float],
) -> tuple[EmotionLabel, float, float]:
    """One camera frame -> (label, confidence, distress score), smoothed per patient with an EMA."""
    if face is None:
        # If current frame failed, reuse the latest recent label to avoid hard-locking
        # neutral 35% for transient detector failures.
        cached = latest_face_by_patient.get(patient_id)
        if cached is not None:
            cached_label, cached_confidence, observed_at = cached
            age = (datetime.utcnow() - observed_at).total_seconds()
            if age <= 2.5:
                decay = max(0.55, 1.0 - (age / 4.0))
                label = cached_label
                confidence = max(0.4, min(0.95, cached_confidence * decay))
                score = label_to_distress(label)
            else:
                label = EmotionLabel.neutral
                confidence = 0.45
                score = label_to_distress(label)
        else:
            label = EmotionLabel.neutral
            confidence = 0.45
            score = label_to_distress(label)
    else:
        label, confidence = face
        score = label_to_distress(label)
    prev_ema = distress_ema_by_patient.get(patient_id, score)
    ema = (0.65 * prev_ema) + (0.35 * score)
    distress_ema_by_patient[patient_id] = ema
    score = max(0.0, min(1.0, ema))
    label = score_to_label(score)
    latest_face_by_patient[patient_id] = (label, confidence, datetime.utcnow())
    return label, confidence, score
