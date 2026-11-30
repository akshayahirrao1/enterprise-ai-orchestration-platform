"""
Mock LLM client implementation for offline development, deterministic testing, and CI.
"""

import time
from typing import Optional
from app.exceptions.handlers import LLMProviderError, LLMTimeoutError
from app.llm.base import BaseLLMClient, LLMResult


class MockLLMClient(BaseLLMClient):
    """
    Deterministic LLM client for tests and environments without local/cloud models.
    """

    def __init__(
        self,
        default_model: str = "mock-model",
        simulate_latency_ms: float = 10.0,
        simulate_error: Optional[str] = None,
        is_healthy: bool = True,
    ):
        self.default_model = default_model
        self.simulate_latency_ms = simulate_latency_ms
        self.simulate_error = simulate_error
        self.is_healthy = is_healthy

    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> LLMResult:
        start_time = time.perf_counter()

        if self.simulate_error == "timeout":
            raise LLMTimeoutError("Simulated LLM timeout")
        elif self.simulate_error:
            raise LLMProviderError(f"Simulated LLM error: {self.simulate_error}")

        resolved_model = model or self.default_model

        # Deterministic generation
        if system_prompt:
            content = f"[{resolved_model}] Response to: '{prompt}' (System: {system_prompt})"
        else:
            content = f"[{resolved_model}] Response to: '{prompt}'"

        # Approximate token estimation: ~1 token per 4 chars
        prompt_tokens = max(1, len(prompt) // 4)
        completion_tokens = max(1, len(content) // 4)
        duration_ms = (time.perf_counter() - start_time) * 1000.0 + self.simulate_latency_ms

        return LLMResult(
            content=content,
            model=resolved_model,
            provider="mock",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            duration_ms=round(duration_ms, 2),
        )

    async def health_check(self) -> bool:
        return self.is_healthy
