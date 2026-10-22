# Sanadi Care Coordination: the compose endpoint

Care coordination runs in Django (`django_app/coordination/`, see its [README](../../django_app/coordination/README.md)). Fixed rules decide what to send, to whom and when. FastAPI only writes the wording.

`fastapi_ai/agent/` holds one endpoint and no database access:

| File | Role |
|---|---|
| `agent/router.py` | `POST /agent/compose`, gated by `X-Internal-Key` (`core/internal_auth.py`); it carries no user JWT |
| `agent/schemas.py` | `ComposeRequest`, `ComposeResponse`, `SignalIn` |
| `agent/compose.py` | One LLM call per requested role |

## Contract

Request:
- `patient_id`
- `urgency`: `urgent` or `digest`
- `roles`: for each of `patient`, `caregiver`, `doctor`, either `null` (not requested) or a list of `{kind, facts}`

Response: `{patient, caregiver, doctor}`. Each is a string for a requested role and `null` otherwise.

## Rules

- **Role-scoped facts.** Each role gets its own LLM call, and its prompt holds only that role's facts. Facts never cross roles, so a caregiver text cannot leak a score, a lab value or a therapy summary. Django splits the facts per role when it detects a signal.
- **`user_id` rule.** Every call goes through `core/llm.py` (alias `sanadi-large`, feature `care_compose`). Urgent runs pass `user_id=None`, so the per-user daily token cap cannot block an escalation. Digest runs pass the patient id.
- **Prompt.** Per-role tone and length, "use only the facts given", no diagnosis, no invented values. Caregiver text speaks only of themes.
- **Validation.** Every requested role needs a JSON object holding a non-empty string of at most 1,200 characters, and no text for a role that was not requested, else the endpoint returns 502. Gateway failures surface as the app-wide `AIUnavailable` 503 or quota 429.

## Failure

Django calls compose with a 30 s timeout (urgent) or 60 s (digest). Any failure (non-200, timeout, or a reply that breaks the contract) makes Django use its own fixed templates (`django_app/coordination/templates.py`) for all roles and record `composed_by=template`. Nothing is retried, so a crisis is never delayed. For a crisis, Django appends the fixed safety line to the patient's LLM text, so the model cannot drop it.

## Design history

[docs/superpowers/specs/2026-10-21-care-coordination-redesign-design.md](../../../docs/superpowers/specs/2026-10-21-care-coordination-redesign-design.md)
