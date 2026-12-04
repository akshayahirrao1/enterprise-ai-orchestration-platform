"""
Mock LLM client implementation for offline development, deterministic testing, and CI.
"""

import time

from app.exceptions.handlers import LLMProviderError, LLMTimeoutError
from app.llm.base import BaseLLMClient, LLMResult
from app.llm.models import estimate_cost_usd


class MockLLMClient(BaseLLMClient):
    """
    Deterministic LLM client for tests and environments without local/cloud models.
    """

    provider_name: str = "mock"

    def __init__(
        self,
        default_model: str = "mock-model",
        simulate_latency_ms: float = 10.0,
        simulate_error: str | None = None,
        fail_first_n_calls: int = 0,
        is_healthy: bool = True,
    ):
        self.default_model = default_model
        self.simulate_latency_ms = simulate_latency_ms
        self.simulate_error = simulate_error
        self.fail_first_n_calls = fail_first_n_calls
        self.is_healthy = is_healthy
        self.call_count = 0
        self.last_request_id: str | None = None
        self.called_models: list[str] = []

    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        request_id: str | None = None,
    ) -> LLMResult:
        self.call_count += 1
        self.last_request_id = request_id
        resolved_model = model or self.default_model
        self.called_models.append(resolved_model)
        start_time = time.perf_counter()

        should_fail = self.simulate_error is not None and (
            self.fail_first_n_calls == 0 or self.call_count <= self.fail_first_n_calls
        )
        if should_fail:
            if self.simulate_error == "timeout":
                raise LLMTimeoutError(
                    "Simulated LLM timeout",
                    provider=self.provider_name,
                    model=resolved_model,
                )
            raise LLMProviderError(
                f"Simulated LLM error: {self.simulate_error}",
                provider=self.provider_name,
                model=resolved_model,
                retryable=True,
            )

        # Deterministic generation
        if system_prompt:
            content = f"[{resolved_model}] Response to: '{prompt}' (System: {system_prompt})"
        else:
            content = f"[{resolved_model}] Response to: '{prompt}'"

        # Approximate token estimation: ~1 token per 4 chars
        prompt_tokens = max(1, len(prompt) // 4)
        completion_tokens = max(1, len(content) // 4)
        duration_ms = (time.perf_counter() - start_time) * 1000.0 + self.simulate_latency_ms
        cost_usd = estimate_cost_usd(resolved_model, prompt_tokens, completion_tokens)

        return LLMResult(
            content=content,
            model=resolved_model,
            provider=self.provider_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            duration_ms=round(duration_ms, 2),
            estimated_cost_usd=cost_usd,
            request_id=request_id,
        )

    async def health_check(self) -> bool:
        return self.is_healthy
