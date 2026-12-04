"""
Unit and integration tests for the /api/v1/chat endpoint.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings
from app.llm import get_llm_client
from app.llm.mock import MockLLMClient
from app.main import create_app


@pytest.mark.asyncio
async def test_chat_endpoint_success(async_client: AsyncClient):
    """Verify POST /api/v1/chat returns 200 with valid ChatResponse."""
    payload = {
        "prompt": "What is enterprise AI orchestration?",
        "temperature": 0.7,
        "max_tokens": 512,
    }
    response = await async_client.post("/api/v1/chat", json=payload)
    assert response.status_code == 200

    data = response.json()
    assert "response" in data
    assert "[test-model]" in data["response"]
    assert data["model"] == "test-model"
    assert data["provider"] == "mock"
    assert "request_id" in data
    assert data["request_id"].startswith("req-")

    # Usage metadata
    usage = data["usage"]
    assert usage["prompt_tokens"] > 0
    assert usage["completion_tokens"] > 0
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
    assert usage["duration_ms"] > 0


@pytest.mark.asyncio
async def test_chat_endpoint_model_override(async_client: AsyncClient):
    """Verify model override parameter is respected by the endpoint."""
    payload = {
        "prompt": "Tell me a joke",
        "model": "llama3.2:1b",
    }
    response = await async_client.post("/api/v1/chat", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["model"] == "llama3.2:1b"
    assert "[llama3.2:1b]" in data["response"]


@pytest.mark.asyncio
async def test_chat_endpoint_custom_request_id(async_client: AsyncClient):
    """Verify incoming X-Request-ID header is propagated into the response."""
    custom_id = "req-custom-audit-id-12345"
    headers = {"X-Request-ID": custom_id}
    payload = {"prompt": "Check correlation ID"}

    response = await async_client.post("/api/v1/chat", json=payload, headers=headers)
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == custom_id
    assert response.json()["request_id"] == custom_id


@pytest.mark.asyncio
async def test_chat_endpoint_empty_prompt_validation(async_client: AsyncClient):
    """Verify empty prompt string is rejected with HTTP 422 Unprocessable Entity."""
    payload = {"prompt": ""}
    response = await async_client.post("/api/v1/chat", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_chat_endpoint_temperature_bounds(async_client: AsyncClient):
    """Verify out-of-bounds temperature is rejected with HTTP 422."""
    payload = {"prompt": "Valid prompt", "temperature": 3.5}
    response = await async_client.post("/api/v1/chat", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_chat_endpoint_provider_failure(test_settings: Settings):
    """Verify LLMProviderError maps to HTTP 502 Bad Gateway with structured JSON."""
    error_mock = MockLLMClient(simulate_error="Connection reset by peer")
    app = create_app(settings=test_settings)
    app.dependency_overrides[get_llm_client] = lambda: error_mock

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/chat", json={"prompt": "Trigger fail"})
        assert response.status_code == 502

        data = response.json()
        assert data["error"] == "LLMProviderError"
        assert "Connection reset by peer" in data["detail"]
        assert "request_id" in data


@pytest.mark.asyncio
async def test_chat_endpoint_timeout_failure(test_settings: Settings):
    """Verify LLMTimeoutError maps to HTTP 504 Gateway Timeout."""
    timeout_mock = MockLLMClient(simulate_error="timeout")
    app = create_app(settings=test_settings)
    app.dependency_overrides[get_llm_client] = lambda: timeout_mock

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/chat", json={"prompt": "Trigger timeout"})
        assert response.status_code == 504

        data = response.json()
        assert data["error"] == "LLMTimeoutError"
        assert "timeout" in data["detail"].lower()
