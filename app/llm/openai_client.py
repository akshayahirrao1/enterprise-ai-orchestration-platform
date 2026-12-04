"""
OpenAI-compatible LLM provider adapter for optional cloud or vLLM/LiteLLM endpoints.
"""

import time
from typing import Any

import httpx

from app.exceptions.handlers import LLMProviderError
from app.llm.base import BaseLLMClient, LLMResult, raise_mapped_httpx_error
from app.llm.models import estimate_cost_usd


class OpenAIClient(BaseLLMClient):
    """
    Adapter for OpenAI and OpenAI-compatible chat completions APIs.
    """

    provider_name: str = "openai"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        default_model: str = "gpt-4o-mini",
        timeout_seconds: float = 60.0,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds

    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        request_id: str | None = None,
    ) -> LLMResult:
        resolved_model = model or self.default_model
        if not self.api_key:
            raise LLMProviderError(
                "OPENAI_API_KEY is not configured.",
                provider=self.provider_name,
                model=resolved_model,
                retryable=False,
            )

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": resolved_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if request_id:
            headers["X-Request-ID"] = request_id

        start_time = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:
            raise_mapped_httpx_error(
                exc=exc,
                provider=self.provider_name,
                model=resolved_model,
                endpoint_desc=self.base_url,
                timeout_seconds=self.timeout_seconds,
            )

        duration_ms = (time.perf_counter() - start_time) * 1000.0

        choices = data.get("choices", [])
        content = ""
        if choices and isinstance(choices[0], dict):
            content = str(choices[0].get("message", {}).get("content", ""))

        usage = data.get("usage", {})
        prompt_tokens = int(usage.get("prompt_tokens", max(1, len(prompt) // 4)))
        completion_tokens = int(usage.get("completion_tokens", max(1, len(content) // 4)))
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
        if not self.api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(
                    f"{self.base_url}/models",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
                return response.status_code == 200
        except Exception:
            return False
