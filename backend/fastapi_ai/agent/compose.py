"""Stateless wording for care-coordination messages. Django picks the signals; this only phrases them."""
from __future__ import annotations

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
- Reply with a JSON object whose keys are exactly the requested roles, each a string."""


class ComposeInvalid(Exception):
    """The model's reply cannot be used."""


def _user_prompt(req: ComposeRequest) -> str:
    blocks = [
        f"ROLE: {role}\n" + json.dumps([s.model_dump() for s in req.roles[role]], default=str)
        for role in _ROLES
        if req.roles.get(role) is not None
    ]
    return f"Urgency: {req.urgency}\n\n" + "\n\n".join(blocks)


async def compose(req: ComposeRequest) -> ComposeResponse:
    result = await llm.achat(
        "large",
        [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": _user_prompt(req)}],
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

    out: dict[str, str | None] = {}
    for role in _ROLES:
        text = data.get(role)
        if req.roles.get(role) is None:
            if text:
                raise ComposeInvalid(f"unrequested role {role} has text")
            out[role] = None
        elif not isinstance(text, str) or not text.strip() or len(text) > _MAX_CHARS:
            raise ComposeInvalid(f"role {role} missing, empty or too long")
        else:
            out[role] = text
    return ComposeResponse(**out)
