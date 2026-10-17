"""End-of-session memory: the session summary, its long-term memory blob, and Postgres consolidation."""
from __future__ import annotations

import copy
import json
import logging
from datetime import datetime
from statistics import fmean
from typing import Any

from core.config import settings
from psychology.affect.text import detect_language
from psychology.schemas import (
    MentalState,
    SessionEndResponse,
    SessionHistoryItem,
    SessionHistoryResponse,
    TherapyMessageInput,
)
from psychology.storage import MemoryStore, SessionRecord, SessionStore

logger = logging.getLogger(__name__)


def avg_distress_turns(messages: list[TherapyMessageInput]) -> float | None:
    scores: list[float] = []
    for m in messages:
        if m.role != "patient":
            continue
        fm = m.fusion_metadata
        if not isinstance(fm, dict):
            continue
        ds = fm.get("distress_score")
        if isinstance(ds, (int, float)):
            scores.append(float(ds))
    if not scores:
        return None
    return fmean(scores)


def finalize_pool_session_memory(
    pool: Any,
    memories: MemoryStore,
    *,
    session_id: str,
    patient_id: int,
    preferred_language: str,
    started_at: datetime,
    summary_dict: dict[str, Any],
    messages_snapshot: list[TherapyMessageInput],
    ended_iso: str,
    session_number: int | None = None,
) -> int:
    """Postgres-only: consolidation LLM, episodic upserts, semantic profile, physician gate (may be deferred).

    When ``session_number`` is set (sync path before ``put_session``), use it for memory metadata.
    When omitted (deferred path after ``put_session``), derive from completed-session count (includes this session).
    Returns number of episodic rows written (or 1 for summary fallback).
    """
    if pool is None:
        return 0
    from psychology.memory_consolidation import run_session_consolidation
    from psychology.repositories import (
        count_completed_psychology_sessions,
        get_semantic_profile_json,
        set_physician_review_required,
        set_semantic_profile_json,
    )

    summary_work = copy.deepcopy(summary_dict)
    stub = SessionRecord(
        session_id=session_id,
        patient_id=patient_id,
        preferred_language=preferred_language,
        started_at=started_at,
        messages=list(messages_snapshot),
    )
    memory_blob = json_for_longterm_memory(stub, summary_work)

    if session_number is not None:
        sess_num = max(1, int(session_number))
    else:
        sess_num = max(1, int(count_completed_psychology_sessions(pool, patient_id)))

    existing_sem = get_semantic_profile_json(pool, patient_id)
    avg_d = avg_distress_turns(messages_snapshot)
    chunks, merged_sem, req_review, review_reason = run_session_consolidation(
        summary_dict=summary_work,
        session_id=session_id,
        patient_id=patient_id,
        preferred_language=preferred_language,
        avg_distress=avg_d,
        existing_semantic=existing_sem,
    )
    base_meta: dict[str, Any] = {
        "session_id": session_id,
        "session_number": sess_num,
        "session_ended_at": ended_iso,
    }
    if chunks:
        for ch in chunks:
            meta = dict(base_meta)
            mt = ch.get("memory_type")
            if mt is not None:
                meta["memory_type"] = mt
            et = ch.get("emotion_at_time")
            if et:
                meta["emotion_at_time"] = et
            ds = ch.get("distress_score")
            if isinstance(ds, (int, float)):
                meta["distress_score"] = float(ds)
            meta["clinical_flag"] = bool(ch.get("clinical_flag"))
            memories.append(patient_id, str(ch.get("text", "")), metadata=meta)
        stored = len(chunks)
    else:
        clinical = bool(summary_work.get("risk_flags"))
        memories.append(
            patient_id,
            memory_blob,
            metadata={
                **base_meta,
                "memory_type": "session_summary",
                "clinical_flag": clinical,
            },
        )
        stored = 1
    if merged_sem is not None:
        set_semantic_profile_json(pool, patient_id, merged_sem)
    if req_review:
        set_physician_review_required(pool, patient_id, True)
        if review_reason:
            logger.info("physician review required after consolidation: %s", review_reason)
    return stored


def memory_translation_hint(patient_blob: str, preferred_language: str) -> str | None:
    det = detect_language((patient_blob or "").strip())
    pref = (preferred_language or "en").strip().lower()
    for tag in ("fr", "ar", "darija", "mixed"):
        if tag in {pref, det}:
            return tag
    return None


def json_for_longterm_memory(session: SessionRecord, summary_dict: dict[str, Any]) -> str:
    """Serialize session summary for embedding; translates patient text when session is FR/ar/darija/mixed."""
    preferred = getattr(session, "preferred_language", "en") or "en"
    patient_blob = " ".join(str(m.content) for m in session.messages if m.role == "patient")
    out_dict = summary_dict
    if settings.psychology_memory_translate_to_english:
        hint = memory_translation_hint(patient_blob, preferred)
        if hint:
            try:
                from psychology.memory_translate import translate_summary_strings_for_embedding

                out_dict = translate_summary_strings_for_embedding(
                    summary_dict, hint=hint, user_id=session.patient_id or None
                )
            except Exception:
                logger.debug("memory translation failed; storing canonical summary blob", exc_info=True)
                out_dict = summary_dict
    return json.dumps(out_dict, ensure_ascii=False)


def build_summary_dict(session: SessionRecord) -> dict[str, Any]:
    patient_msgs = [msg.content for msg in session.messages if msg.role == "patient"]
    last_user = patient_msgs[-1:] or [""]
    risk_flags: list[str] = []
    joined = " ".join(patient_msgs).lower()
    for token in ("suicide", "hurt myself", "hopeless", "worthless"):
        if token in joined:
            risk_flags.append(token)
    last_state = session.last_state
    if isinstance(last_state, MentalState):
        ls = last_state.value
    elif isinstance(last_state, str):
        ls = last_state
    else:
        ls = MentalState.neutral.value
    return {
        "session_id": session.session_id,
        "last_state": ls,
        "last_patient_message_excerpt": last_user[0][:200],
        "risk_flags": risk_flags,
        "breakthroughs": [],
        "triggers": [],
        "emotions_trail": [
            (m.fusion_metadata or {}).get("label")
            for m in session.messages
            if isinstance(m.fusion_metadata, dict)
        ],
        "techniques_used": [
            str((m.fusion_metadata or {}).get("technique_used"))
            for m in session.messages
            if m.role == "assistant"
            and isinstance(m.fusion_metadata, dict)
            and (m.fusion_metadata or {}).get("technique_used")
        ],
        "session_phases_seen": [
            str((m.fusion_metadata or {}).get("session_phase"))
            for m in session.messages
            if m.role == "assistant"
            and isinstance(m.fusion_metadata, dict)
            and (m.fusion_metadata or {}).get("session_phase")
        ],
    }


def _schedule_post_therapy_coordination(patient_id: int) -> None:
    """Best-effort enqueue of the care agent after a therapy session row is saved (a broker error is logged, not raised)."""
    from psychology.repositories import spawn_therapy_session_coordination

    spawn_therapy_session_coordination(patient_id)


def session_history(pool: Any, patient_id: int, limit: int) -> SessionHistoryResponse:
    if pool is None:
        return SessionHistoryResponse(patient_id=patient_id, items=[])
    from psychology.repositories import list_psychology_session_history

    rows = list_psychology_session_history(pool, patient_id, limit)
    items: list[SessionHistoryItem] = []
    for r in rows:
        ended_at = r.get("ended_at")
        started_at = r.get("started_at")
        if ended_at is None or started_at is None:
            continue
        summary_raw = r.get("session_summary_json")
        summary = summary_raw if isinstance(summary_raw, dict) else {}
        excerpt = str(summary.get("last_patient_message_excerpt") or "").strip()
        techs_raw = summary.get("techniques_used") or []
        techniques: list[str] = []
        if isinstance(techs_raw, list):
            for t in techs_raw:
                if isinstance(t, str) and (s := t.strip()):
                    techniques.append(s)
        techniques = techniques[:12]
        risk = summary.get("risk_flags") or []
        has_risk = isinstance(risk, list) and len(risk) > 0
        ls = r.get("last_state")
        items.append(
            SessionHistoryItem(
                session_id=str(r["session_id"]),
                started_at=started_at,
                ended_at=ended_at,
                preferred_language=str(r.get("preferred_language") or "en"),
                last_state=str(ls) if ls else None,
                excerpt=excerpt,
                techniques=techniques,
                has_risk_flags=has_risk,
            ),
        )
    return SessionHistoryResponse(patient_id=patient_id, items=items)


def end_session(
    sessions: SessionStore,
    memories: MemoryStore,
    pool: Any,
    session_id: str,
    patient_id: int,
    background_tasks: Any | None = None,
) -> SessionEndResponse:
    session = sessions.get_session(session_id)
    if session is None:
        raise KeyError(session_id)
    session.ended_at = datetime.utcnow()
    summary_dict = build_summary_dict(session)
    session.session_summary_json = summary_dict
    ended_iso = ""
    if session.ended_at:
        ended_iso = session.ended_at.isoformat() + "Z"

    sess_num = 1
    defer = bool(getattr(settings, "psychology_consolidation_defer", True))

    if pool is not None and defer:
        sessions.put_session(session)
        _schedule_post_therapy_coordination(patient_id)
        messages_snapshot = list(session.messages)
        started_at = session.started_at
        preferred_language = session.preferred_language

        def finalize() -> None:
            try:
                finalize_pool_session_memory(
                    pool,
                    memories,
                    session_id=session.session_id,
                    patient_id=patient_id,
                    preferred_language=preferred_language,
                    started_at=started_at,
                    summary_dict=summary_dict,
                    messages_snapshot=messages_snapshot,
                    ended_iso=ended_iso,
                    session_number=None,
                )
            except Exception:
                logger.exception("psychology.session.end deferred finalize failed session_id=%s", session_id)
        if background_tasks is not None:
            background_tasks.add_task(finalize)
        else:
            finalize()
        logger.info("psychology.session.end session_id=%s patient_id=%s deferred_finalize=1", session_id, patient_id)
        return SessionEndResponse(
            session_id=session_id,
            summary_stored=True,
            stored_memory_items=0,
        )

    if pool is not None:
        from psychology.repositories import count_completed_psychology_sessions

        prev = count_completed_psychology_sessions(pool, patient_id)
        sess_num = prev + 1
        stored_n = finalize_pool_session_memory(
            pool,
            memories,
            session_id=session.session_id,
            patient_id=patient_id,
            preferred_language=session.preferred_language,
            started_at=session.started_at,
            summary_dict=summary_dict,
            messages_snapshot=list(session.messages),
            ended_iso=ended_iso,
            session_number=sess_num,
        )
        sessions.put_session(session)
        _schedule_post_therapy_coordination(patient_id)
        logger.info("psychology.session.end session_id=%s patient_id=%s", session_id, patient_id)
        return SessionEndResponse(
            session_id=session_id,
            summary_stored=True,
            stored_memory_items=stored_n,
        )

    memory_blob = json_for_longterm_memory(session, summary_dict)
    clinical = bool(summary_dict.get("risk_flags"))
    memories.append(
        patient_id,
        memory_blob,
        metadata={
            "session_id": session.session_id,
            "session_number": sess_num,
            "session_ended_at": ended_iso,
            "memory_type": "session_summary",
            "clinical_flag": clinical,
        },
    )
    stored_n = 1
    sessions.put_session(session)
    logger.info("psychology.session.end session_id=%s patient_id=%s", session_id, patient_id)
    return SessionEndResponse(
        session_id=session_id,
        summary_stored=True,
        stored_memory_items=stored_n,
    )
