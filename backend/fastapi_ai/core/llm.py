"""Azure OpenAI gateway: every model call in FastAPI goes through chat / achat / embed."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal

import openai

from core.config import settings

logger = logging.getLogger(__name__)

Tier = Literal["small", "large"]

_TIMEOUT_S = 120.0
_EMBED_BATCH = 64
# Timeouts and 429s are transient; anything else from the SDK fails fast.
_RETRYABLE = (openai.APITimeoutError, openai.RateLimitError)

_c: openai.AzureOpenAI | None = None
_ac: openai.AsyncAzureOpenAI | None = None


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
        _c = openai.AzureOpenAI(**_client_kwargs())
    return _c


def _aclient() -> openai.AsyncAzureOpenAI:
    global _ac
    if _ac is None:
        _ac = openai.AsyncAzureOpenAI(**_client_kwargs())
    return _ac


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
    return ChatResult(
        text=resp.choices[0].message.content or "",
        prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
        deployment=deployment,
    )


def _unavailable(exc: openai.OpenAIError) -> AIUnavailable:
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
        except openai.OpenAIError as exc:
            raise _unavailable(exc) from exc


async def _awith_retry(fn, **kwargs):
    for attempt in (1, 2):
        try:
            return await fn(**kwargs)
        except _RETRYABLE as exc:
            if attempt == 2:
                raise _unavailable(exc) from exc
            logger.info("Azure OpenAI transient error, retrying once: %s", exc)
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
    kwargs = _build_request(tier, messages, response_format, images, temperature, max_tokens)
    resp = _with_retry(_client().chat.completions.create, **kwargs)
    return _result(resp, kwargs["model"])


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
    _require_configured()
    kwargs = _build_request(tier, messages, response_format, images, temperature, max_tokens)
    resp = await _awith_retry(_aclient().chat.completions.create, **kwargs)
    return _result(resp, kwargs["model"])


def embed(texts: list[str], *, user_id: int | None, feature: str) -> list[list[float]]:
    if not texts:
        return []
    _require_configured()
    deployment = settings.azure_openai_deployment_embedding
    if not deployment:
        raise AIUnavailable("Azure OpenAI embedding deployment is not configured")
    out: list[list[float]] = []
    for i in range(0, len(texts), _EMBED_BATCH):
        resp = _with_retry(_client().embeddings.create, model=deployment, input=texts[i : i + _EMBED_BATCH])
        out.extend(d.embedding for d in resp.data)
    return out
