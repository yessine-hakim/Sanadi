# Observability (phase 2): brainstorm notes

Date: 2026-10-15 · Status: **brainstorm, paused by the owner, not an approved spec**
Phase **2** of the [platform upgrade roadmap](2026-10-14-platform-upgrade-roadmap.md). Resume from "Open questions" below; the next step is answering question 1, then the full design and spec.

## Goal

When something fails in a demo, you can see what failed and where. One request id follows a request through Next.js → Django → FastAPI → LiteLLM. Errors from all three apps land in one place, with alerts. Every LLM call is traced (prompt, reply, cost, latency), which matters most for judging the therapist's quality in project C.

## Constraints

- Demo/portfolio project with fake patients: free tiers are acceptable.
- Must stay cheap, and must not add heavy services to the Standard_B4ms VM, which already runs the torch models.
- Health-data hygiene even on demo data: no names or document contents in error events; traces carry user ids, never names.

## Current state (2026-10-15)

- No logging configuration in Django or FastAPI (no `LOGGING`, no `dictConfig`); default text logs only.
- No request or correlation ids anywhere.
- No Sentry or other error tracking; no Next.js `error.tsx`/`global-error.tsx`.
- LiteLLM proxy (`backend/litellm_config.yaml.example`) has `general_settings` and `litellm_settings` but no callbacks.
- Django → FastAPI calls use `httpx` with `X-Internal-Key` (places to forward a request id): `documents/services/pipeline.py`, `nutrition/views.py`, `monitoring/views.py`, `core/auth_views.py`, `monitoring/management/commands/run_coordination_agent.py`.

## Planned scope (from the roadmap)

1. Sentry on Django, FastAPI and Next.js.
2. JSON logs with a request id generated at the edge (or taken from an incoming `X-Request-ID`) and passed through every hop.
3. LLM tracing through LiteLLM's Langfuse callback.

## Options under discussion (question 1)

1. **Hosted free tiers (recommended):** Sentry Developer plan for errors and Langfuse Cloud Hobby plan for LLM traces. Nothing runs on the VM; setup is DSNs and keys in env files. Data leaves your infrastructure, but it is fake demo data; Sentry scrubs PII by default, and Langfuse traces carry user ids only.
2. **Self-hosted on the VM:** GlitchTip (Sentry-compatible) and self-hosted Langfuse. Langfuse v3 needs ClickHouse, Redis and S3-style storage: several GB of RAM competing with torch on a 16 GB VM, and more to operate.
3. **Logs only:** JSON logs with request ids, read with `docker compose logs`. Free and simple, but no alerts, no trace viewer for the therapist, and nothing to show in a demo.

## Open questions (resume here)

1. Hosted free tiers, self-hosted, or logs only (above).
2. Where the request id is born: Next.js (covers browser → backend) or Caddy/Django and FastAPI edges only.
3. Sentry sample rates (errors 100%; performance tracing on or off for the demo).
4. Langfuse: trace every LLM call or only the therapist (`feature="companion"`), and whether prompts and replies are stored in full or redacted.
5. Alert channel for Sentry (email is the default).
6. Whether the usage metering in `core/llm.py` (per-user daily token cap) should also tag Langfuse traces with the user id and feature, or stay app-only.
