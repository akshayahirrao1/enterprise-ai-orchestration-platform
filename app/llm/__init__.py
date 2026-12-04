from typing import Annotated

from fastapi import Depends

from app.config.settings import Settings, get_settings
from app.llm.base import BaseLLMClient, LLMResult
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.llm.models import ModelMetadata, estimate_cost_usd, get_model_metadata
from app.llm.ollama import OllamaClient
from app.llm.openai_client import OpenAIClient


def get_llm_client(settings: Annotated[Settings, Depends(get_settings)]) -> BaseLLMClient:
    """Factory creating the primary LLM client based on application configuration."""
    provider = settings.default_llm_provider.lower()
    if provider == "ollama":
        return OllamaClient(
            base_url=settings.ollama_base_url,
            default_model=settings.default_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if provider == "openai":
        return OpenAIClient(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            default_model=settings.default_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    return MockLLMClient(default_model=settings.default_model)


def get_llm_gateway(
    settings: Annotated[Settings, Depends(get_settings)],
    primary_client: Annotated[BaseLLMClient, Depends(get_llm_client)],
) -> LLMGateway:
    """Factory creating the LLMGateway with registered providers, retries, and fallback."""
    default_provider = settings.default_llm_provider.lower()

    providers: dict[str, BaseLLMClient] = {
        default_provider: primary_client,
    }

    if "ollama" not in providers:
        providers["ollama"] = OllamaClient(
            base_url=settings.ollama_base_url,
            default_model=settings.default_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if "mock" not in providers:
        providers["mock"] = MockLLMClient(default_model=settings.default_model)
    if "openai" not in providers and settings.openai_api_key:
        providers["openai"] = OpenAIClient(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            default_model=settings.default_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    return LLMGateway(
        providers=providers,
        default_provider=default_provider,
        fallback_provider=settings.fallback_provider,
        fallback_model=settings.fallback_model if settings.fallback_provider else None,
        max_retries=settings.llm_max_retries,
        backoff_factor=settings.llm_retry_backoff_factor,
        base_wait_seconds=settings.llm_retry_base_wait_seconds,
    )


__all__ = [
    "BaseLLMClient",
    "LLMGateway",
    "LLMResult",
    "MockLLMClient",
    "ModelMetadata",
    "OllamaClient",
    "OpenAIClient",
    "estimate_cost_usd",
    "get_llm_client",
    "get_llm_gateway",
    "get_model_metadata",
]
