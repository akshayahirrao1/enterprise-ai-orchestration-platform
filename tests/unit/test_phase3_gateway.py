"""
Unit tests for Phase 3 LLM Gateway: retries, fallback, metadata, cost estimation,
OpenAI-compatible adapter, and request ID propagation.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings, get_settings
from app.exceptions.handlers import AllProvidersFailedError, InvalidModelError, LLMProviderError
from app.llm import get_llm_gateway
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.llm.models import estimate_cost_usd, get_model_metadata
from app.llm.openai_client import OpenAIClient
from app.main import create_app


def test_model_catalog_and_cost_estimation():
    """Verify catalog metadata and USD cost calculations for local vs cloud models."""
    local_meta = get_model_metadata("llama3.2:3b")
    assert local_meta is not None
    assert local_meta.is_local is True
    assert estimate_cost_usd("llama3.2:3b", 1000, 1000) == 0.0

    cloud_meta = get_model_metadata("gpt-4o-mini")
    assert cloud_meta is not None
    assert cloud_meta.is_local is False
    cost = estimate_cost_usd("gpt-4o-mini", prompt_tokens=1000, completion_tokens=500)
    assert cost == pytest.approx(0.00015 + 0.0003)

    assert get_model_metadata("unknown-model-xyz") is None
    assert estimate_cost_usd("unknown-model-xyz", 500, 500) == 0.0


@pytest.mark.asyncio
async def test_gateway_retries_transient_error_and_recovers():
    """Verify Tenacity retries transient errors up to max_retries and succeeds."""
    flaky_primary = MockLLMClient(
        default_model="primary-model",
        simulate_error="Temporary glitch",
        fail_first_n_calls=2,
    )
    gateway = LLMGateway(
        providers={"primary": flaky_primary},
        default_provider="primary",
        max_retries=2,
        base_wait_seconds=0.0,
    )

    result = await gateway.generate(prompt="Recover please", request_id="req-retry-1")
    assert flaky_primary.call_count == 3
    assert result.attempts == 3
    assert result.fallback_used is False
    assert result.request_id == "req-retry-1"
    assert flaky_primary.last_request_id == "req-retry-1"


@pytest.mark.asyncio
async def test_gateway_does_not_retry_invalid_model_error():
    """Verify non-retryable InvalidModelError fails immediately without retrying."""
    primary = MockLLMClient()

    async def fail_invalid(*args, **kwargs):
        primary.call_count += 1
        raise InvalidModelError("Unknown model")

    primary.generate = fail_invalid  # type: ignore[method-assign]
    gateway = LLMGateway(
        providers={"primary": primary},
        default_provider="primary",
        max_retries=3,
        base_wait_seconds=0.0,
    )

    with pytest.raises(InvalidModelError):
        await gateway.generate(prompt="Test")
    assert primary.call_count == 1


@pytest.mark.asyncio
async def test_gateway_falls_back_when_primary_exhausts_retries():
    """Verify gateway fails over to fallback provider/model after primary fails."""
    failing_primary = MockLLMClient(
        default_model="primary-model",
        simulate_error="Primary down",
    )
    healthy_fallback = MockLLMClient(default_model="fallback-default")

    gateway = LLMGateway(
        providers={"ollama": failing_primary, "mock": healthy_fallback},
        default_provider="ollama",
        fallback_provider="mock",
        fallback_model="llama3.2:1b",
        max_retries=1,
        base_wait_seconds=0.0,
    )

    result = await gateway.generate(prompt="Need fallback", request_id="req-fb-1")
    assert failing_primary.call_count == 2
    assert healthy_fallback.call_count == 1
    assert result.fallback_used is True
    assert result.attempts == 3
    assert result.provider == "mock"
    assert result.model == "llama3.2:1b"
    assert healthy_fallback.last_request_id == "req-fb-1"


@pytest.mark.asyncio
async def test_gateway_raises_all_providers_failed_when_both_fail():
    """Verify AllProvidersFailedError is raised when primary and fallback both fail."""
    p1 = MockLLMClient(simulate_error="Primary failed")
    p2 = MockLLMClient(simulate_error="Fallback failed")

    gateway = LLMGateway(
        providers={"ollama": p1, "openai": p2},
        default_provider="ollama",
        fallback_provider="openai",
        fallback_model="gpt-4o-mini",
        max_retries=1,
        base_wait_seconds=0.0,
    )

    with pytest.raises(AllProvidersFailedError) as exc_info:
        await gateway.generate(prompt="Doomed")
    assert exc_info.value.status_code == 503
    assert len(exc_info.value.details["attempts"]) == 2


@pytest.mark.asyncio
async def test_gateway_unknown_provider_override_raises_invalid_model_error():
    """Verify requesting an unregistered provider raises InvalidModelError (HTTP 400)."""
    gateway = LLMGateway(
        providers={"mock": MockLLMClient()},
        default_provider="mock",
    )
    with pytest.raises(InvalidModelError):
        await gateway.generate(prompt="Hi", provider="nonexistent")


@pytest.mark.asyncio
async def test_openai_client_missing_api_key_is_non_retryable():
    """Verify OpenAIClient rejects missing API key cleanly without retrying."""
    client = OpenAIClient(api_key="", default_model="gpt-4o-mini")
    assert await client.health_check() is False

    with pytest.raises(LLMProviderError) as exc_info:
        await client.generate(prompt="Hello")
    assert exc_info.value.retryable is False
    assert "OPENAI_API_KEY" in exc_info.value.message


@pytest.mark.asyncio
async def test_openai_client_parses_response_and_calculates_cost():
    """Verify OpenAIClient sends X-Request-ID, parses JSON, and computes USD cost."""
    client = OpenAIClient(api_key="sk-test-key", default_model="gpt-4o-mini")

    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "choices": [{"message": {"content": "Hello from OpenAI adapter!"}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
    }
    mock_response.raise_for_status = MagicMock()

    mock_async_http = AsyncMock()
    mock_async_http.post.return_value = mock_response
    mock_async_http.__aenter__.return_value = mock_async_http
    mock_async_http.__aexit__.return_value = None

    with patch("app.llm.openai_client.httpx.AsyncClient", return_value=mock_async_http):
        result = await client.generate(
            prompt="Hi",
            system_prompt="Be concise",
            request_id="req-oai-1",
        )

    assert result.content == "Hello from OpenAI adapter!"
    assert result.provider == "openai"
    assert result.model == "gpt-4o-mini"
    assert result.prompt_tokens == 1000
    assert result.completion_tokens == 500
    assert result.estimated_cost_usd == pytest.approx(0.00045)
    assert result.request_id == "req-oai-1"

    _, call_kwargs = mock_async_http.post.call_args
    assert call_kwargs["headers"]["X-Request-ID"] == "req-oai-1"


@pytest.mark.asyncio
async def test_chat_api_propagates_request_id_and_fallback_metadata(test_settings: Settings):
    """Verify /api/v1/chat returns consistent request_id, fallback_used, and attempts."""
    failing_ollama = MockLLMClient(simulate_error="Ollama offline")
    backup_mock = MockLLMClient(default_model="llama3.2:1b")

    gateway = LLMGateway(
        providers={"ollama": failing_ollama, "mock": backup_mock},
        default_provider="ollama",
        fallback_provider="mock",
        fallback_model="llama3.2:1b",
        max_retries=1,
        base_wait_seconds=0.0,
    )

    app = create_app(settings=test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_llm_gateway] = lambda: gateway

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/chat", json={"prompt": "Check fallback"})
        assert response.status_code == 200

        data = response.json()
        assert data["request_id"] == response.headers["X-Request-ID"]
        assert data["fallback_used"] is True
        assert data["attempts"] == 3
        assert data["provider"] == "mock"
        assert data["usage"]["estimated_cost_usd"] == 0.0

        ready_resp = await client.get("/health/ready")
        assert ready_resp.status_code == 200
        ready_data = ready_resp.json()
        assert ready_data["status"] == "ready"
        assert ready_data["components"]["provider:mock"] == "ready"
