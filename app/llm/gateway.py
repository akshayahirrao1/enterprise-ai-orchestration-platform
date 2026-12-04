"""
Provider-Agnostic LLM Gateway with retries, fallback routing, and request correlation.
"""

import logging
from typing import Any

from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.exceptions.handlers import (
    AllProvidersFailedError,
    InvalidModelError,
    LLMProviderError,
    LLMTimeoutError,
)
from app.llm.base import BaseLLMClient, LLMResult
from app.observability.metrics import get_metrics_registry
from app.observability.tracing import get_tracer

logger = logging.getLogger("enterprise-ai-orchestrator.gateway")


def _is_retryable_exception(exc: BaseException) -> bool:
    """Retry only transient timeouts or retryable provider failures."""
    if isinstance(exc, LLMTimeoutError):
        return True
    if isinstance(exc, LLMProviderError):
        return exc.retryable
    return False


class LLMGateway:
    """
    Central gateway coordinating LLM providers, retries, fallbacks, and telemetry.
    """

    def __init__(
        self,
        providers: dict[str, BaseLLMClient],
        default_provider: str,
        fallback_provider: str | None = None,
        fallback_model: str | None = None,
        max_retries: int = 2,
        backoff_factor: float = 1.5,
        base_wait_seconds: float = 0.5,
    ):
        if default_provider not in providers:
            raise ValueError(f"Default provider '{default_provider}' is not registered.")
        self.providers = providers
        self.default_provider = default_provider
        self.fallback_provider = fallback_provider
        self.fallback_model = fallback_model
        self.max_retries = max(0, max_retries)
        self.backoff_factor = max(1.0, backoff_factor)
        self.base_wait_seconds = max(0.0, base_wait_seconds)

    async def _invoke_with_retries(
        self,
        client: BaseLLMClient,
        prompt: str,
        model: str | None,
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
        request_id: str | None,
        attempt_counter: list[int],
    ) -> LLMResult:
        """Execute a single provider call with Tenacity exponential backoff."""
        max_attempts = 1 + self.max_retries

        wait_strategy = wait_exponential(
            multiplier=self.base_wait_seconds,
            exp_base=self.backoff_factor,
            min=self.base_wait_seconds,
            max=10.0,
        )

        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(max_attempts),
            wait=wait_strategy,
            retry=retry_if_exception(_is_retryable_exception),
            reraise=True,
        ):
            with attempt:
                attempt_counter[0] += 1
                return await client.generate(
                    prompt=prompt,
                    model=model,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    request_id=request_id,
                )

        raise LLMProviderError("Unexpected retry loop termination.")  # pragma: no cover

    @staticmethod
    def _record_success_telemetry(result: LLMResult) -> None:
        metrics = get_metrics_registry()
        lbls = {"provider": result.provider, "model": result.model}
        metrics.inc("llm_requests_total", labels={**lbls, "status": "success"})
        metrics.inc(
            "llm_tokens_total", value=result.prompt_tokens, labels={**lbls, "token_type": "prompt"}
        )
        metrics.inc(
            "llm_tokens_total",
            value=result.completion_tokens,
            labels={**lbls, "token_type": "completion"},
        )
        metrics.inc("llm_estimated_cost_usd_total", value=result.estimated_cost_usd, labels=lbls)
        metrics.observe("llm_latency_ms", value=result.duration_ms, labels=lbls)
        if result.fallback_used:
            metrics.inc("llm_fallback_total", labels=lbls)

    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        provider: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        request_id: str | None = None,
    ) -> LLMResult:
        """
        Execute an inference request with retries and optional fallback provider/model.
        """
        target_provider = (provider or self.default_provider).lower()
        if target_provider not in self.providers:
            raise InvalidModelError(
                f"Unknown LLM provider '{target_provider}'. "
                f"Available providers: {sorted(self.providers.keys())}"
            )

        primary_client = self.providers[target_provider]
        attempt_history: list[dict[str, Any]] = []
        attempt_counter = [0]

        with get_tracer().start_span(
            "llm.generate",
            kind="client",
            attributes={"provider": target_provider, "model": model or "default"},
        ) as span:
            try:
                result = await self._invoke_with_retries(
                    client=primary_client,
                    prompt=prompt,
                    model=model,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    request_id=request_id,
                    attempt_counter=attempt_counter,
                )
                result.attempts = attempt_counter[0]
                result.fallback_used = False
                result.request_id = request_id
                span.set_attribute("provider", result.provider)
                span.set_attribute("model", result.model)
                span.set_attribute("fallback_used", False)
                self._record_success_telemetry(result)
                return result
            except InvalidModelError:
                get_metrics_registry().inc(
                    "llm_requests_total",
                    labels={
                        "provider": target_provider,
                        "model": model or "default",
                        "status": "invalid",
                    },
                )
                raise
            except (LLMTimeoutError, LLMProviderError) as primary_exc:
                attempt_history.append(
                    {
                        "provider": target_provider,
                        "model": model,
                        "error": primary_exc.__class__.__name__,
                        "detail": primary_exc.message,
                    }
                )
                logger.warning(
                    f"[{request_id or 'no-req-id'}] Primary provider '{target_provider}' failed: "
                    f"{primary_exc.message}"
                )

                # Determine if a fallback target is configured and distinct from failed primary
                has_fallback_provider = (
                    self.fallback_provider is not None
                    and self.fallback_provider in self.providers
                    and (
                        self.fallback_provider != target_provider
                        or (self.fallback_model is not None and self.fallback_model != model)
                    )
                )
                if not has_fallback_provider:
                    get_metrics_registry().inc(
                        "llm_requests_total",
                        labels={
                            "provider": target_provider,
                            "model": model or "default",
                            "status": "error",
                        },
                    )
                    raise

                fb_provider = self.fallback_provider
                assert fb_provider is not None
                fb_client = self.providers[fb_provider]
                fb_model = self.fallback_model

                logger.info(
                    f"[{request_id or 'no-req-id'}] Failing over to provider='{fb_provider}', "
                    f"model='{fb_model or 'default'}'"
                )

                try:
                    fb_result = await self._invoke_with_retries(
                        client=fb_client,
                        prompt=prompt,
                        model=fb_model,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        request_id=request_id,
                        attempt_counter=attempt_counter,
                    )
                    fb_result.attempts = attempt_counter[0]
                    fb_result.fallback_used = True
                    fb_result.request_id = request_id
                    span.set_attribute("provider", fb_result.provider)
                    span.set_attribute("model", fb_result.model)
                    span.set_attribute("fallback_used", True)
                    self._record_success_telemetry(fb_result)
                    return fb_result
                except (LLMTimeoutError, LLMProviderError, InvalidModelError) as fb_exc:
                    attempt_history.append(
                        {
                            "provider": fb_provider,
                            "model": fb_model,
                            "error": fb_exc.__class__.__name__,
                            "detail": str(fb_exc),
                        }
                    )
                    get_metrics_registry().inc(
                        "llm_requests_total",
                        labels={
                            "provider": fb_provider,
                            "model": fb_model or "default",
                            "status": "error",
                        },
                    )
                    raise AllProvidersFailedError(
                        message=(
                            f"Primary provider '{target_provider}' and fallback '{fb_provider}' "
                            f"both failed."
                        ),
                        attempts=attempt_history,
                    ) from fb_exc

    async def health_check(self) -> bool:
        """Return True if the default provider (or fallback) is healthy."""
        statuses = await self.health_check_all()
        return statuses.get(self.default_provider, False) or (
            self.fallback_provider is not None and statuses.get(self.fallback_provider, False)
        )

    async def health_check_all(self) -> dict[str, bool]:
        """Check health of all registered providers."""
        results: dict[str, bool] = {}
        for name, client in self.providers.items():
            results[name] = await client.health_check()
        return results
