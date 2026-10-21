"""Stateless wording for care-coordination messages. Django picks the signals; this only phrases them."""
from __future__ import annotations

import asyncio
import json

from agent.schemas import ComposeRequest, ComposeResponse
from core import llm

_ROLES = ("patient", "caregiver", "doctor")
_MAX_CHARS = 1200

_SYSTEM = """You write short care-coordination messages for a diabetes platform.
Rules:
- Use only the facts given. Do not diagnose or invent values.
- Patient: warm and plain, up to 2 sentences.
- Caregiver: up to 3 sentences; caregiver text speaks only of themes, never numbers or private details.
- Doctor: clinical and concise, up to 4 sentences.
- Reply with a JSON object with the single key named by the ROLE you are given, whose value is a string."""


class ComposeInvalid(Exception):
    """The model's reply cannot be used."""


def _user_prompt(req: ComposeRequest, role: str) -> str:
    signals = json.dumps([s.model_dump() for s in req.roles[role]], default=str)
    return f"Urgency: {req.urgency}\n\nROLE: {role}\n{signals}"


async def _compose_role(req: ComposeRequest, role: str) -> str:
    # One call per role: the model never sees another role's facts, so it cannot leak them.
    result = await llm.achat(
        "large",
        [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": _user_prompt(req, role)}],
        user_id=None if req.urgency == "urgent" else req.patient_id,
        feature="care_compose",
        temperature=0.3,
        max_tokens=1024,
        response_format={"type": "json_object"},
    )
    try:
        data = json.loads(result.text)
    except ValueError as exc:
        raise ComposeInvalid("reply is not JSON") from exc
    if not isinstance(data, dict):
        raise ComposeInvalid("reply is not an object")
    if any(data.get(other) for other in _ROLES if other != role):
        raise ComposeInvalid(f"reply for {role} has text for another role")
    text = data.get(role)
    if not isinstance(text, str) or not text.strip() or len(text) > _MAX_CHARS:
        raise ComposeInvalid(f"role {role} missing, empty or too long")
    return text


async def compose(req: ComposeRequest) -> ComposeResponse:
    requested = [r for r in _ROLES if req.roles.get(r) is not None]
    texts = await asyncio.gather(*(_compose_role(req, r) for r in requested))
    return ComposeResponse(**dict(zip(requested, texts)))
