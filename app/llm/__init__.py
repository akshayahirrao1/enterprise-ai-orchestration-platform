from typing import Annotated

from fastapi import Depends

from app.config.settings import Settings, get_settings
from app.llm.base import BaseLLMClient, LLMResult
from app.llm.mock import MockLLMClient
from app.llm.ollama import OllamaClient


def get_llm_client(settings: Annotated[Settings, Depends(get_settings)]) -> BaseLLMClient:
    """Factory creating an LLM client based on application configuration."""
    provider = settings.default_llm_provider.lower()
    if provider == "ollama":
        return OllamaClient(
            base_url=settings.ollama_base_url,
            default_model=settings.default_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    return MockLLMClient(default_model=settings.default_model)


__all__ = ["BaseLLMClient", "LLMResult", "MockLLMClient", "OllamaClient", "get_llm_client"]
