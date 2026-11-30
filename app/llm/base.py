"""
Abstract Base LLM Client defining the standard provider-agnostic interface.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


@dataclass
class LLMResult:
    """Standardized representation of an LLM generation result."""

    content: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    duration_ms: float


class BaseLLMClient(ABC):
    """Abstract interface that all LLM provider adapters must implement."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> LLMResult:
        """
        Generate completion for the given prompt.

        Args:
            prompt: User input string.
            model: Optional model identifier override.
            system_prompt: Optional system instruction.
            temperature: Sampling temperature.
            max_tokens: Maximum tokens in response.

        Returns:
            LLMResult containing response content and metadata.
        """
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Verify provider availability."""
        pass
