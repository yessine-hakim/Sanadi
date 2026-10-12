"""Direct DB access for the care-coordination agent.

Runs in-process against the shared connection pool (core.db.get_connection_pool),
the same pool agent/router.py already uses for /coordinate/all's patient query.

Replaces the old MCP stdio subprocess (agent/mcp_server.py): that spawned a
fresh Python process per run_coordination call to reach four functions living
in this same codebase and DB -- pure protocol overhead with no decoupling
benefit, since nothing outside this process ever attached to that server.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from core.db import get_connection_pool

logger = logging.getLogger(__name__)


def _week_start() -> str:
    today = datetime.now(timezone.utc).date()
    monday = today - timedelta(days=today.weekday())
    return str(monday)


def get_nutrition_summary(patient_id: int) -> dict:
    """Weekly wellness plan status, skipped exercise sessions (7d), active nutrition goal."""
    result: dict = {"patient_id": patient_id, "plan": None, "skipped_sessions": 0, "goal": None}
    pool = get_connection_pool()
    if pool is None:
        result["error"] = "db pool unavailable"
        return result
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                week = _week_start()
                cur.execute(
                    """
                    SELECT status, fitness_level, goal, week_start
                    FROM nutrition_weeklywellnessplan
                    WHERE patient_id = %s AND week_start >= %s::date - INTERVAL '7 days'
                    ORDER BY week_start DESC
                    LIMIT 1
                    """,
                    (patient_id, week),
                )
                row = cur.fetchone()
                if row:
                    result["plan"] = {
                        "status": row[0], "fitness_level": row[1],
                        "goal": row[2], "week_start": str(row[3]),
                    }

                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM nutrition_exercisesession
                    WHERE patient_id = %s AND status = 'skipped'
                      AND scheduled_for >= NOW() - INTERVAL '7 days'
                    """,
                    (patient_id,),
                )
                result["skipped_sessions"] = cur.fetchone()[0]

                cur.execute(
                    """
                    SELECT target_calories_kcal, target_carbs_g, target_protein_g
                    FROM nutrition_nutritiongoal
                    WHERE patient_id = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (patient_id,),
                )
                row = cur.fetchone()
                if row:
                    result["goal"] = {
                        "calories": row[0], "carbs_g": row[1], "protein_g": row[2],
                    }
    except Exception as exc:
        logger.warning("get_nutrition_summary failed for patient=%s: %s", patient_id, exc)
        result["error"] = str(exc)
    return result


def get_psychology_state(patient_id: int) -> dict:
    """Emotion check-in, therapy session counts, crisis flags, latest completed session summary."""
    result: dict = {
        "patient_id": patient_id,
        "emotion": None,
        "sessions_7d": 0,
        "open_crisis": 0,
        "last_completed_session": None,
    }
    pool = get_connection_pool()
    if pool is None:
        result["error"] = "db pool unavailable"
        return result
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT dominant_emotion, distress_level, summary, assessed_at
                    FROM psychology_emotionassessment
                    WHERE patient_id = %s
                    ORDER BY assessed_at DESC
                    LIMIT 1
                    """,
                    (patient_id,),
                )
                row = cur.fetchone()
                if row:
                    result["emotion"] = {
                        "dominant_emotion": row[0], "distress_level": row[1],
                        "summary": row[2], "assessed_at": str(row[3]),
                    }

                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM psychology_therapysession
                    WHERE patient_id = %s AND started_at >= NOW() - INTERVAL '7 days'
                    """,
                    (patient_id,),
                )
                result["sessions_7d"] = cur.fetchone()[0]

                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM psychology_psychologycrisisevent
                    WHERE patient_id = %s AND acknowledged_at IS NULL
                    """,
                    (patient_id,),
                )
                result["open_crisis"] = cur.fetchone()[0]

                cur.execute(
                    """
                    SELECT session_id::text, started_at, ended_at, last_state, session_summary_json
                    FROM psychology_psychologysession
                    WHERE patient_id = %s AND ended_at IS NOT NULL
                    ORDER BY ended_at DESC
                    LIMIT 1
                    """,
                    (patient_id,),
                )
                srow = cur.fetchone()
                if srow:
                    raw_summary = srow[4]
                    summary_obj: dict | None = None
                    if isinstance(raw_summary, dict):
                        summary_obj = raw_summary
                    elif raw_summary not in (None, "") and isinstance(raw_summary, str):
                        try:
                            loaded = json.loads(raw_summary)
                            summary_obj = loaded if isinstance(loaded, dict) else None
                        except json.JSONDecodeError:
                            summary_obj = None
                    if summary_obj is not None:
                        dumped = json.dumps(summary_obj, ensure_ascii=False)
                        if len(dumped) > 7000:
                            summary_obj = {
                                "_truncated": True,
                                "preview": dumped[:6900],
                            }
                    result["last_completed_session"] = {
                        "session_id": srow[0],
                        "started_at": str(srow[1]) if srow[1] else None,
                        "ended_at": str(srow[2]) if srow[2] else None,
                        "last_state": srow[3],
                        "summary": summary_obj,
                    }
    except Exception as exc:
        logger.warning("get_psychology_state failed for patient=%s: %s", patient_id, exc)
        result["error"] = str(exc)
    return result


def get_care_team(patient_id: int) -> dict:
    """The patient's linked doctor and all accepted caregivers."""
    result: dict = {"patient_id": patient_id, "doctor": None, "caregivers": []}
    pool = get_connection_pool()
    if pool is None:
        result["error"] = "db pool unavailable"
        return result
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT u.id, u.first_name, u.last_name, u.username,
                           COALESCE(dp.specialization, '')
                    FROM users_patientdoctorlink pdl
                    JOIN users_user u ON pdl.doctor_id = u.id
                    LEFT JOIN users_doctorprofile dp ON dp.user_id = u.id
                    WHERE pdl.patient_id = %s
                    LIMIT 1
                    """,
                    (patient_id,),
                )
                row = cur.fetchone()
                if row:
                    name = f"{row[1]} {row[2]}".strip() or row[3]
                    result["doctor"] = {
                        "id": row[0], "name": name, "specialization": row[4],
                    }

                cur.execute(
                    """
                    SELECT u.id, u.first_name, u.last_name, u.username,
                           COALESCE(cp.relationship, '')
                    FROM documents_patientcaregiverlink pcl
                    JOIN users_user u ON pcl.caregiver_id = u.id
                    LEFT JOIN users_caregiverprofile cp ON cp.user_id = u.id
                    WHERE pcl.patient_id = %s AND pcl.status = 'accepted'
                    """,
                    (patient_id,),
                )
                result["caregivers"] = [
                    {"id": r[0], "name": f"{r[1]} {r[2]}".strip() or r[3], "relationship": r[4]}
                    for r in cur.fetchall()
                ]
    except Exception as exc:
        logger.warning("get_care_team failed for patient=%s: %s", patient_id, exc)
        result["error"] = str(exc)
    return result


def dispatch_update(
    patient_id: int,
    recipient_type: str,
    message: str,
    title: str,
    recipient_id: int | None = None,
) -> dict:
    """Deliver care-agent text: patient/doctor -> Monitoring alert; caregiver -> Care Circle FamilyUpdate."""
    result: dict = {"ok": False, "family_update_id": None, "health_alert_id": None, "recipient_type": recipient_type}
    rt = (recipient_type or "").strip().lower()
    pool = get_connection_pool()
    if pool is None:
        result["error"] = "db pool unavailable"
        return result
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                if rt == "caregiver":
                    if recipient_id is None:
                        result["error"] = "recipient_id is required when recipient_type is caregiver"
                        return result
                    cur.execute(
                        """
                        INSERT INTO carecircle_familyupdate
                            (patient_id, caregiver_id, summary, source, created_at)
                        VALUES (%s, %s, %s, 'agent', NOW())
                        RETURNING id
                        """,
                        (patient_id, recipient_id, message),
                    )
                    result["family_update_id"] = cur.fetchone()[0]
                elif rt in ("patient", "doctor"):
                    cur.execute(
                        """
                        INSERT INTO monitoring_healthalert
                            (patient_id, risk_assessment_id, title, message, severity, status,
                             triggered_at, resolved_at, created_at, agent_audience)
                        VALUES (%s, NULL, %s, %s, 'info', 'active', NOW(), NULL, NOW(), %s)
                        RETURNING id
                        """,
                        (patient_id, title, message, rt),
                    )
                    result["health_alert_id"] = cur.fetchone()[0]
                else:
                    result["error"] = f"Unknown recipient_type: {recipient_type!r}"
                    return result
            conn.commit()
        result["ok"] = True
    except Exception as exc:
        logger.warning("dispatch_update failed for patient=%s recipient=%s: %s", patient_id, recipient_type, exc)
        result["error"] = str(exc)
    return result
