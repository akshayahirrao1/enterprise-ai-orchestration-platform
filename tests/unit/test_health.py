"""
Unit tests for the health and readiness endpoints.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings
from app.llm import get_llm_client
from app.llm.mock import MockLLMClient
from app.main import create_app


@pytest.mark.asyncio
async def test_health_liveness(async_client: AsyncClient):
    """Verify GET /health returns 200 with valid HealthResponse schema."""
    response = await async_client.get("/health")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "healthy"
    assert data["app_name"] == "Test-AI-Orchestrator"
    assert data["version"] == "0.1.0"
    assert data["environment"] == "test"
    assert "timestamp" in data


@pytest.mark.asyncio
async def test_health_readiness_ready(async_client: AsyncClient):
    """Verify GET /health/ready returns 200 and 'ready' when dependencies are healthy."""
    response = await async_client.get("/health/ready")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "ready"
    assert data["components"]["llm_gateway"] == "ready"


@pytest.mark.asyncio
async def test_health_readiness_degraded(test_settings: Settings):
    """Verify GET /health/ready reports 'degraded' when LLM gateway is down."""
    unhealthy_mock = MockLLMClient(is_healthy=False)
    app = create_app(settings=test_settings)
    app.dependency_overrides[get_llm_client] = lambda: unhealthy_mock

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health/ready")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "degraded"
        assert data["components"]["llm_gateway"] == "unavailable"
