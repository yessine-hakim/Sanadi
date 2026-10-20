"""PsychologyService, the companion's per-message pipeline: affect perception (text, face, voice in
psychology.affect) and fusion, crisis scoring over the session's history, therapy policy (mental state,
safety tier), knowledge-base retrieval, patient memory, and the LLM reply through core.llm.

Safety beats cost: a patient over the daily AI cap who is in crisis still gets the safe reply and the
crisis escalation. create_psychology_service wires the Postgres stores when a DB pool exists and falls back
to in-memory stores otherwise (unit tests, no database). Short-term memory keeps the last MAX_SHORT_MEMORY
messages.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
import logging
from statistics import fmean
import uuid
from typing import Any

from core.config import settings
from core.llm import AIQuotaExceeded

from psychology import session_memory, therapy_policy as policy
from psychology.affect.face import FaceEmotionModel
from psychology.affect.fusion import fuse, smooth_face_frame
from psychology.affect.text import TextEmotionModel, crisis_probability as text_crisis_probability, detect_language
from psychology.affect.voice import SpeechEmotionModel
from psychology.schemas import (
    CrisisEvent,
    EmotionFrameResponse,
    EmotionLabel,
    FusionOutput,
    MentalState,
    MessageRequest,
    MessageResponse,
    SessionEndResponse,
    SessionHistoryResponse,
    SessionSnapshotResponse,
    SessionStartResponse,
    TherapyMessageInput,
    TrendPoint,
    TrendResponse,
)
from psychology.kb_retrieval import resolve_kb_retrieval_limit
from psychology.knowledge_ingestion import get_knowledge_base
from psychology.storage import (
    CrisisStore,
    InMemoryCrisisStore,
    InMemoryMemoryStore,
    InMemorySessionStore,
    InMemoryTrendStore,
    MemoryStore,
    SessionRecord,
    SessionStore,
    TrendStore,
)
from psychology.therapy_policy import CRISIS_THRESHOLD, MIN_RETRIEVAL_SCORE, SAFE_CRISIS_REPLY  # noqa: F401 (re-exported)

logger = logging.getLogger(__name__)


DISTRESS_THRESHOLDS: dict[MentalState, tuple[float, float]] = {
    MentalState.neutral: (0.0, 0.34),
    MentalState.anxious: (0.35, 0.59),
    MentalState.distressed: (0.60, 0.79),
    MentalState.depressed: (0.80, 0.99),
}
MAX_SHORT_MEMORY = 10


@dataclass
class SessionData:
    session_id: str
    patient_id: int
    started_at: datetime
    preferred_language: str
    messages: list[TherapyMessageInput] = field(default_factory=list)
    ended_at: datetime | None = None
    last_state: MentalState | None = None


class PsychologyService:
    def __init__(
        self,
        pool: Any | None = None,
        sessions: SessionStore | None = None,
        crisis_events: CrisisStore | None = None,
        emotion_logs: TrendStore | None = None,
        memories: MemoryStore | None = None,
    ) -> None:
        self._pool = pool
        self._sessions = sessions or InMemorySessionStore()
        self._crisis_events = crisis_events or InMemoryCrisisStore()
        self._emotion_logs = emotion_logs or InMemoryTrendStore()
        self._memories = memories or InMemoryMemoryStore()
        self._knowledge_base = get_knowledge_base()
        self._face = FaceEmotionModel()
        self._speech = SpeechEmotionModel()
        self._text = TextEmotionModel()
        self._latest_face_by_patient: dict[int, tuple[EmotionLabel, float, datetime]] = {}
        self._face_distress_ema_by_patient: dict[int, float] = {}

    def start_session(self, patient_id: int, preferred_language: str) -> SessionStartResponse:
        started = datetime.utcnow()
        if self._pool is not None:
            from psychology.repositories import get_physician_review_required

            if get_physician_review_required(self._pool, patient_id):
                return SessionStartResponse(
                    patient_id=patient_id,
                    started_at=started,
                    allowed=False,
                    block_reason="Physician review is required before starting another AI session.",
                    physician_review_required=True,
                    memory_items_loaded=0,
                )
        session_id = str(uuid.uuid4())
        self._sessions.create_session(
            SessionRecord(
                session_id=session_id,
                patient_id=patient_id,
                preferred_language=preferred_language,
                started_at=started,
            )
        )
        memories = self._memories.top(patient_id, 3)
        logger.info("psychology.session.start patient_id=%s session_id=%s", patient_id, session_id)
        return SessionStartResponse(
            session_id=session_id,
            patient_id=patient_id,
            started_at=started,
            memory_items_loaded=min(3, len(memories)),
            allowed=True,
            physician_review_required=False,
        )

    def handle_message(self, payload: MessageRequest) -> MessageResponse:
        raw_session = self._sessions.get_session(payload.session_id)
        if raw_session is None:
            raise KeyError(payload.session_id)
        session = SessionData(
            session_id=raw_session.session_id,
            patient_id=raw_session.patient_id,
            started_at=raw_session.started_at,
            preferred_language=raw_session.preferred_language,
            messages=raw_session.messages,
            ended_at=raw_session.ended_at,
            last_state=MentalState(raw_session.last_state) if raw_session.last_state else None,
        )
        language_detected = detect_language(payload.text)
        crisis_probability = text_crisis_probability(payload.text)
        hist = list(raw_session.crisis_score_history)
        hist.append(crisis_probability)
        hist = hist[-8:]
        raw_session.crisis_score_history = hist
        crisis_detected = policy.crisis_trigger(crisis_probability, hist)
        logger.info(
            "psychology.message crisis_prob=%.3f crisis=%s session_id=%s",
            crisis_probability,
            crisis_detected,
            payload.session_id,
        )
        fusion = self._fusion(payload)
        trend_slope = self._trend_slope(payload.patient_id)
        mental_state = policy.classify_mental_state(fusion.distress_score, crisis_detected, trend_slope)
        kb_limit = resolve_kb_retrieval_limit(payload.text, mental_state)
        mem_lim = max(3, min(12, int(settings.psychology_memory_search_limit)))
        try:
            kb_context = self._knowledge_base.search(
                payload.text,
                language=language_detected,
                limit=kb_limit,
                mental_state=mental_state,
                user_id=payload.patient_id or None,
            )
            memory_items = self._memories.search_by_message(
                payload.patient_id,
                payload.text,
                mem_lim,
                recency_boost=True,
            )
        except AIQuotaExceeded:
            # Safety over cost: an over-cap patient in crisis still gets the safe reply and escalation.
            if not crisis_detected:
                raise
            logger.warning("psychology.crisis retrieval skipped: AI quota exceeded patient_id=%s", payload.patient_id)
            kb_context, memory_items = [], []
        anomaly_flags: list[str] = []
        retrieval_quality = policy.retrieval_quality(kb_context)
        if retrieval_quality != "ok":
            anomaly_flags.append(f"retrieval_{retrieval_quality}")
        session_phase = policy.session_phase(raw_session.messages)
        prior_techniques = policy.extract_recent_techniques(raw_session.messages, limit=5)
        health_context: dict[str, Any] = {}
        if self._pool is not None:
            from psychology.repositories import get_patient_health_context

            health_context = get_patient_health_context(self._pool, payload.patient_id)
        session.last_state = mental_state

        fusion_meta = json.loads(fusion.model_dump_json())
        fusion_meta["crisis_probability"] = crisis_probability
        fusion_meta["language_detected"] = language_detected
        patient_msg = TherapyMessageInput(
            role="patient",
            content=payload.text,
            fusion_metadata=fusion_meta,
        )
        session.messages.append(patient_msg)
        session.messages[:] = session.messages[-MAX_SHORT_MEMORY:]

        if crisis_detected:
            self._record_crisis(payload.patient_id, payload.session_id, crisis_probability)
            reply = SAFE_CRISIS_REPLY
            recommendation = "notify_clinician_immediately"
            technique = "safety_protocol"
            safety_mode = "crisis_guard"
        else:
            recommendation = policy.recommendation(mental_state)
            base_technique = policy.technique_for_state(mental_state)
            technique = policy.progress_technique_for_state(mental_state, base_technique, prior_techniques)
            safety_tier = policy.safety_tier(crisis_probability)
            reply, recommendation, technique, llm_anomalies, safety_mode = policy.therapy_reply_multimodal(
                user_text=payload.text,
                mental_state=mental_state,
                language_detected=language_detected,
                recommendation=recommendation,
                technique=technique,
                kb_context=kb_context,
                memory_items=memory_items,
                health_context=health_context,
                fusion=fusion,
                retrieval_quality=retrieval_quality,
                safety_tier=safety_tier,
                session_phase=session_phase,
                patient_id=payload.patient_id,
            )
            anomaly_flags.extend(llm_anomalies)
            if safety_tier == "elevated":
                anomaly_flags.append("safety_elevated")

        assistant_msg = TherapyMessageInput(
            role="assistant",
            content=reply,
            fusion_metadata={
                "technique_used": technique,
                "recommendation": recommendation,
                "session_phase": session_phase,
                "safety_mode": safety_mode,
                "continuity_memory_count": len(memory_items),
            },
        )
        session.messages.append(assistant_msg)
        session.messages[:] = session.messages[-MAX_SHORT_MEMORY:]

        point = TrendPoint(timestamp=datetime.utcnow(), distress_score=fusion.distress_score, state=mental_state)
        self._emotion_logs.append(payload.patient_id, point)
        jump = policy.distress_jump_anomaly(raw_session.messages, fusion.distress_score)
        if jump:
            anomaly_flags.append("fusion_abrupt_jump")
        raw_session.messages = session.messages
        raw_session.last_state = session.last_state.value if session.last_state else None
        raw_session.ended_at = session.ended_at
        self._sessions.put_session(raw_session)

        physician_review_required = False
        if self._pool is not None:
            from psychology.repositories import get_physician_review_required

            physician_review_required = get_physician_review_required(self._pool, payload.patient_id)

        logger.info(
            "psychology.message.complete mental_state=%s distress=%.3f retrieval_quality=%s anomalies=%s",
            mental_state.value,
            fusion.distress_score,
            retrieval_quality,
            ",".join(anomaly_flags) if anomaly_flags else "none",
        )
        return MessageResponse(
            session_id=payload.session_id,
            reply=reply,
            emotion=fusion.label,
            distress_score=fusion.distress_score,
            language_detected=language_detected,
            technique_used=technique,
            recommendation=recommendation,
            crisis_detected=crisis_detected,
            mental_state=mental_state,
            fusion=fusion,
            physician_review_required=physician_review_required,
            anomaly_flags=anomaly_flags,
            retrieval_quality=retrieval_quality,
        )

    def detect_emotion_frame(self, patient_id: int, frame_base64: str) -> EmotionFrameResponse:
        label, confidence, score = smooth_face_frame(
            patient_id,
            self._face.infer(frame_base64),
            self._latest_face_by_patient,
            self._face_distress_ema_by_patient,
        )
        ms = policy.classify_mental_state(score, crisis_detected=False, trend_slope=0.0)
        self._emotion_logs.append(
            patient_id,
            TrendPoint(timestamp=datetime.utcnow(), distress_score=score, state=ms),
        )
        return EmotionFrameResponse(
            patient_id=patient_id,
            label=label,
            confidence=confidence,
            distress_score=score,
        )

    def get_session(self, session_id: str) -> SessionSnapshotResponse:
        session = self._sessions.get_session(session_id)
        if session is None:
            raise KeyError(session_id)
        return SessionSnapshotResponse(
            session_id=session.session_id,
            patient_id=session.patient_id,
            started_at=session.started_at,
            ended_at=session.ended_at,
            messages=session.messages,
            last_state=MentalState(session.last_state) if session.last_state else None,
        )

    def get_trends(self, patient_id: int) -> TrendResponse:
        points = self._emotion_logs.recent(patient_id, 7)
        return TrendResponse(
            patient_id=patient_id,
            window_size=7,
            slope=self._trend_slope(patient_id),
            points=points,
        )

    def list_session_history(self, patient_id: int, limit: int = 25) -> SessionHistoryResponse:
        return session_memory.session_history(self._pool, patient_id, limit)

    def list_crisis_events(self, patient_id: int | None = None) -> list[CrisisEvent]:
        return self._crisis_events.list(patient_id)

    def acknowledge_crisis(self, event_id: str, patient_id: int | None) -> bool:
        if self._pool is None:
            return False
        from psychology.repositories import acknowledge_crisis_event

        return acknowledge_crisis_event(self._pool, event_id, patient_id)

    def clear_physician_gate(self, patient_id: int) -> None:
        if self._pool is None:
            return
        from psychology.repositories import clear_physician_review_required

        clear_physician_review_required(self._pool, patient_id)

    def end_session(self, session_id: str, patient_id: int, background_tasks: Any | None = None) -> SessionEndResponse:
        return session_memory.end_session(self._sessions, self._memories, self._pool, session_id, patient_id, background_tasks)

    def _fusion(self, payload: MessageRequest) -> FusionOutput:
        return fuse(
            payload,
            text_model=self._text,
            speech_model=self._speech,
            face_model=self._face,
            latest_face_by_patient=self._latest_face_by_patient,
        )

    def _trend_slope(self, patient_id: int) -> float:
        points = self._emotion_logs.recent(patient_id, 7)
        if len(points) < 2:
            return 0.0
        x_mean = (len(points) - 1) / 2
        y_mean = fmean(p.distress_score for p in points)
        numerator = sum((idx - x_mean) * (point.distress_score - y_mean) for idx, point in enumerate(points))
        denominator = sum((idx - x_mean) ** 2 for idx in range(len(points)))
        return 0.0 if denominator == 0 else numerator / denominator

    def _record_crisis(self, patient_id: int, session_id: str, probability: float) -> None:
        self._crisis_events.add(
            CrisisEvent(
                id=str(uuid.uuid4()),
                patient_id=patient_id,
                session_id=session_id,
                probability=probability,
                action_taken="Safe response returned + physician review gate raised",
                created_at=datetime.utcnow(),
            )
        )
        if self._pool is not None:
            from psychology.repositories import set_physician_review_required

            set_physician_review_required(self._pool, patient_id, True)
        logger.warning("psychology.crisis.trigger patient_id=%s session_id=%s prob=%.3f", patient_id, session_id, probability)

    def warm_face_vit_bundle_if_needed(self) -> None:
        self._face.warm_if_needed()

    def warm_heavy_psychology_caches(self) -> None:
        """Prefetch local transformers used by psychology paths (no HF Inference calls at startup)."""
        if self._text.use_hf():
            try:
                self._text.infer_local("warmup.")
            except Exception:
                logger.debug("psychology local text classifier warm skipped", exc_info=True)
        try:
            self.warm_face_vit_bundle_if_needed()
        except Exception:
            logger.debug("psychology face ViT warm skipped", exc_info=True)


def create_psychology_service() -> PsychologyService:
    from core.db import get_connection_pool
    from psychology.patient_memory import build_memory_store
    from psychology.repositories import PsqlCrisisStore, PsqlSessionStore, PsqlTrendStore

    memories = build_memory_store()
    pool = get_connection_pool()
    if pool is not None:
        return PsychologyService(
            pool=pool,
            sessions=PsqlSessionStore(pool),
            crisis_events=PsqlCrisisStore(pool),
            emotion_logs=PsqlTrendStore(pool),
            memories=memories,
        )
    return PsychologyService(memories=memories)
