"""Judge models for the offline evaluation harnesses (DeepEval, RAGAS), served by the Azure OpenAI deployment
the product itself uses. Needs the packages in requirements-eval.txt; importing this module does not."""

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
            return settings.azure_openai_deployment_large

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
            return f"azure:{settings.azure_openai_deployment_large}"

    return GatewayJudge()


def langchain_judge() -> Any:
    """For RAGAS. Calls Azure directly through LangChain, so these calls are not metered by the gateway."""
    from langchain_openai import AzureChatOpenAI

    return AzureChatOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        api_key=settings.azure_openai_api_key,
        api_version=settings.azure_openai_api_version,
        azure_deployment=settings.azure_openai_deployment_large,
        temperature=0.0,
    )
