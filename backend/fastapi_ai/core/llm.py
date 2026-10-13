"""Azure OpenAI gateway: every model call in FastAPI goes through chat / achat / embed."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from time import sleep as _sleep
from typing import Any, Literal

import openai

from core.config import settings
from core.db import get_connection_pool

logger = logging.getLogger(__name__)

Tier = Literal["small", "large"]

_TIMEOUT_S = 120.0
_DB_TIMEOUT_S = 2  # a dead DB behind a live pool must not stall every model call for the pool's 30 s default
_EMBED_BATCH = 64
_RETRY_DELAY_S = 2.0  # a rate-limited deployment needs a moment; an instant retry just fails again
# Timeouts and 429s are transient; anything else from the SDK fails fast.
_RETRYABLE = (openai.APITimeoutError, openai.RateLimitError)

_c: openai.AzureOpenAI | None = None


class AIQuotaExceeded(Exception):
    """Per-user daily token cap reached."""


class AIUnavailable(Exception):
    """Gateway unconfigured or the model call failed after retry."""


@dataclass(frozen=True)
class ChatResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    deployment: str


def is_configured() -> bool:
    s = settings
    return bool(
        s.azure_openai_endpoint
        and s.azure_openai_api_key
        and s.azure_openai_deployment_small
        and s.azure_openai_deployment_large
    )


def _client_kwargs() -> dict[str, Any]:
    return dict(
        azure_endpoint=settings.azure_openai_endpoint,
        api_key=settings.azure_openai_api_key,
        api_version=settings.azure_openai_api_version,
        timeout=_TIMEOUT_S,
        max_retries=0,  # retry policy lives here, not in the SDK
    )


def _client() -> openai.AzureOpenAI:
    global _c
    if _c is None:
        try:
            _c = openai.AzureOpenAI(**_client_kwargs())
        except (openai.OpenAIError, ValueError) as exc:
            raise _unavailable(exc) from exc
    return _c


def _tokens_today(user_id: int) -> int:
    pool = get_connection_pool()
    if pool is None:
        logger.warning("Token cap check skipped: DB pool unavailable")
        return 0
    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with pool.connection(timeout=_DB_TIMEOUT_S) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0) FROM monitoring_aiusage"
            " WHERE user_id = %s AND created_at >= %s",
            (user_id, midnight),
        )
        return int(cur.fetchone()[0])


def _record_usage(
    *, user_id: int | None, feature: str, tier: str, deployment: str, prompt_tokens: int, completion_tokens: int
) -> None:
    pool = get_connection_pool()
    if pool is None:
        logger.warning("Usage not recorded: DB pool unavailable")
        return
    with pool.connection(timeout=_DB_TIMEOUT_S) as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitoring_aiusage"
            " (user_id, feature, tier, deployment, prompt_tokens, completion_tokens, created_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (user_id, feature, tier, deployment, max(0, prompt_tokens), max(0, completion_tokens),
             datetime.now(timezone.utc)),
        )
        conn.commit()


def _check_cap(user_id: int | None) -> None:
    cap = settings.ai_daily_token_cap_per_user
    if user_id is None or cap <= 0:
        return
    try:
        used = _tokens_today(user_id)
    except Exception:
        logger.warning("Token cap check failed; allowing the call", exc_info=True)
        return
    if used >= cap:
        raise AIQuotaExceeded(f"Daily AI token cap of {cap} reached")


def _meter(**row: Any) -> None:
    try:
        _record_usage(**row)
    except Exception:
        logger.warning("Failed to record AI usage", exc_info=True)


def _require_configured() -> None:
    if not is_configured():
        raise AIUnavailable("Azure OpenAI is not configured")


def _build_request(
    tier: Tier,
    messages: list[dict],
    response_format: dict | None,
    images: list[str] | None,
    temperature: float | None,
    max_tokens: int | None,
) -> dict[str, Any]:
    deployment = settings.azure_openai_deployment_large if tier == "large" else settings.azure_openai_deployment_small
    msgs = [dict(m) for m in messages]
    if images:
        last = next((m for m in reversed(msgs) if m.get("role") == "user"), None)
        if last is None:
            raise ValueError("images require a user message")
        content = last["content"]
        parts = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
        parts += [{"type": "image_url", "image_url": {"url": u}} for u in images]
        last["content"] = parts
    kwargs: dict[str, Any] = {"model": deployment, "messages": msgs}
    for key, val in (("response_format", response_format), ("temperature", temperature), ("max_tokens", max_tokens)):
        if val is not None:
            kwargs[key] = val
    return kwargs


def _result(resp: Any, deployment: str) -> ChatResult:
    usage = resp.usage
    choice = resp.choices[0]
    if choice.message.content is None:
        logger.warning("Model returned no content (finish_reason=%s)", getattr(choice, "finish_reason", None))
    return ChatResult(
        text=choice.message.content or "",
        prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
        deployment=deployment,
    )


def _unavailable(exc: Exception) -> AIUnavailable:
    logger.warning("Azure OpenAI call failed: %s", exc)
    return AIUnavailable(str(exc))


def _with_retry(fn, **kwargs):
    for attempt in (1, 2):
        try:
            return fn(**kwargs)
        except _RETRYABLE as exc:
            if attempt == 2:
                raise _unavailable(exc) from exc
            logger.info("Azure OpenAI transient error, retrying once: %s", exc)
            _sleep(_RETRY_DELAY_S)
        except openai.OpenAIError as exc:
            raise _unavailable(exc) from exc


def chat(
    tier: Tier,
    messages: list[dict],
    *,
    user_id: int | None,
    feature: str,
    response_format: dict | None = None,
    images: list[str] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> ChatResult:
    _require_configured()
    _check_cap(user_id)
    kwargs = _build_request(tier, messages, response_format, images, temperature, max_tokens)
    resp = _with_retry(_client().chat.completions.create, **kwargs)
    res = _result(resp, kwargs["model"])
    _meter(user_id=user_id, feature=feature, tier=tier, deployment=res.deployment,
           prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens)
    return res


async def achat(
    tier: Tier,
    messages: list[dict],
    *,
    user_id: int | None,
    feature: str,
    response_format: dict | None = None,
    images: list[str] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> ChatResult:
    # The sync client is thread-safe and loop-agnostic; an async client's connection pool is bound to the
    # loop that opened it, and crisis coordination runs asyncio.run in fresh daemon-thread loops.
    return await asyncio.to_thread(
        chat, tier, messages, user_id=user_id, feature=feature, response_format=response_format,
        images=images, temperature=temperature, max_tokens=max_tokens,
    )


def embed(texts: list[str], *, user_id: int | None, feature: str) -> list[list[float]]:
    if not texts:
        return []
    _require_configured()
    deployment = settings.azure_openai_deployment_embedding
    if not deployment:
        raise AIUnavailable("Azure OpenAI embedding deployment is not configured")
    _check_cap(user_id)
    out: list[list[float]] = []
    for i in range(0, len(texts), _EMBED_BATCH):
        resp = _with_retry(
            _client().embeddings.create, model=deployment, input=texts[i : i + _EMBED_BATCH],
            dimensions=settings.qdrant_vector_size,
        )
        out.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
        _meter(user_id=user_id, feature=feature, tier="embedding", deployment=deployment,
               prompt_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0, completion_tokens=0)
    return out


def transcribe(audio: bytes, *, filename: str, language: str | None, user_id: int | None, feature: str) -> str:
    _require_configured()
    deployment = settings.azure_openai_deployment_transcribe
    if not deployment:
        raise AIUnavailable("Azure OpenAI transcription deployment is not configured")
    _check_cap(user_id)
    kwargs: dict[str, Any] = {"model": deployment, "file": (filename, audio), "temperature": 0}
    if language:
        kwargs["language"] = language
    resp = _with_retry(_client().audio.transcriptions.create, **kwargs)
    usage = getattr(resp, "usage", None)
    # shortcut: whisper bills per minute and reports no tokens, so those calls meter as 0 and never reach the
    # daily token cap; upgrade to a duration-based cap when speech spend matters.
    _meter(user_id=user_id, feature=feature, tier="transcribe", deployment=deployment,
           prompt_tokens=getattr(usage, "input_tokens", 0) or 0, completion_tokens=getattr(usage, "output_tokens", 0) or 0)
    return (resp.text or "").strip()
