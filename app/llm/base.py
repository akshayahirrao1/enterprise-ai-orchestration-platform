"""
Abstract Base LLM Client defining the standard provider-agnostic interface.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import NoReturn

import httpx

from app.exceptions.handlers import InvalidModelError, LLMProviderError, LLMTimeoutError


@dataclass
class LLMResult:
    """Standardized representation of an LLM generation result."""

    content: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    duration_ms: float
    estimated_cost_usd: float = 0.0
    fallback_used: bool = False
    attempts: int = 1
    request_id: str | None = None


class BaseLLMClient(ABC):
    """Abstract interface that all LLM provider adapters must implement."""

    provider_name: str = "base"

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        request_id: str | None = None,
    ) -> LLMResult:
        """
        Generate completion for the given prompt.

        Args:
            prompt: User input string.
            model: Optional model identifier override.
            system_prompt: Optional system instruction.
            temperature: Sampling temperature.
            max_tokens: Maximum tokens in response.
            request_id: Optional correlation ID propagated to provider calls.

        Returns:
            LLMResult containing response content and metadata.
        """
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Verify provider availability."""
        pass


def raise_mapped_httpx_error(
    exc: Exception,
    provider: str,
    model: str,
    endpoint_desc: str,
    timeout_seconds: float,
) -> NoReturn:
    """Translate httpx transport/HTTP errors into structured domain exceptions."""
    if isinstance(exc, httpx.TimeoutException):
        raise LLMTimeoutError(
            f"{provider} request timed out after {timeout_seconds}s",
            provider=provider,
            model=model,
        ) from exc
    if isinstance(exc, httpx.ConnectError):
        raise LLMProviderError(
            f"Failed to connect to {provider} at {endpoint_desc}",
            provider=provider,
            model=model,
            retryable=True,
        ) from exc
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code
        if status_code == 404:
            raise InvalidModelError(
                f"{provider} model '{model}' not found: {exc.response.text}"
            ) from exc
        retryable = status_code >= 500 or status_code == 429
        raise LLMProviderError(
            f"{provider} API returned error {status_code}: {exc.response.text}",
            provider=provider,
            model=model,
            retryable=retryable,
        ) from exc
    raise LLMProviderError(
        f"Unexpected error communicating with {provider}: {str(exc)}",
        provider=provider,
        model=model,
        retryable=True,
    ) from exc
