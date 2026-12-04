"""
Ollama LLM provider adapter for local model inference.
"""

import time
from typing import Any

import httpx

from app.llm.base import BaseLLMClient, LLMResult, raise_mapped_httpx_error


class OllamaClient(BaseLLMClient):
    """
    Adapter for Ollama local inference server.
    """

    provider_name: str = "ollama"

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        default_model: str = "llama3.2:3b",
        timeout_seconds: float = 60.0,
    ):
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
        payload: dict[str, Any] = {
            "model": resolved_model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if system_prompt:
            payload["system"] = system_prompt

        headers: dict[str, str] = {}
        if request_id:
            headers["X-Request-ID"] = request_id

        start_time = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    f"{self.base_url}/api/generate",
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

        content = str(data.get("response", ""))
        prompt_tokens = int(data.get("prompt_eval_count", max(1, len(prompt) // 4)))
        completion_tokens = int(data.get("eval_count", max(1, len(content) // 4)))

        return LLMResult(
            content=content,
            model=resolved_model,
            provider=self.provider_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            duration_ms=round(duration_ms, 2),
            estimated_cost_usd=0.0,
            request_id=request_id,
        )

    async def health_check(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self.base_url}/api/version")
                return response.status_code == 200
        except Exception:
            return False
