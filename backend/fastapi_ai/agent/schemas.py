from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


# ── Care-coordination compose (wording only; Django decides what to send) ─────

class SignalIn(BaseModel):
    kind: str
    facts: dict


class ComposeRequest(BaseModel):
    patient_id: int
    urgency: Literal["urgent", "digest"]
    roles: dict[Literal["patient", "caregiver", "doctor"], list[SignalIn] | None]


class ComposeResponse(BaseModel):
    patient: str | None = None
    caregiver: str | None = None
    doctor: str | None = None
