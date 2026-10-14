"""Judge models for the offline evaluation harnesses (DeepEval, RAGAS), served by the same LiteLLM proxy alias
the product itself uses. Needs the `eval` group (`uv sync --all-packages --group dev --group eval`); importing this module does not."""

from __future__ import annotations

from typing import Any

from core import llm
from core.config import settings


def judge_configured() -> bool:
    return llm.is_configured()


def deepeval_judge() -> Any:
    from deepeval.models import DeepEvalBaseLLM

    class GatewayJudge(DeepEvalBaseLLM):
        def load_model(self) -> str:
            return settings.llm_model_large

        # No `schema` parameter on purpose: DeepEval then retries without it and parses JSON from the reply.
        def generate(self, prompt: str) -> str:
            return llm.chat(
                "large", [{"role": "user", "content": prompt}], user_id=None, feature="eval.judge", temperature=0
            ).text

        async def a_generate(self, prompt: str) -> str:
            res = await llm.achat(
                "large", [{"role": "user", "content": prompt}], user_id=None, feature="eval.judge", temperature=0
            )
            return res.text

        def get_model_name(self) -> str:
            return f"gateway:{settings.llm_model_large}"

    return GatewayJudge()


def langchain_judge() -> Any:
    """For RAGAS. Calls the LiteLLM proxy directly through LangChain, so these calls are not metered by the gateway."""
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model_large,
        temperature=0.0,
    )
