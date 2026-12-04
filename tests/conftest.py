"""
Pytest configuration and shared fixtures for the test suite.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings, get_settings
from app.llm import get_llm_client
from app.llm.mock import MockLLMClient
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Fixture providing test-specific settings."""
    return Settings(
        APP_NAME="Test-AI-Orchestrator",
        APP_ENV="test",
        DEBUG=True,
        DEFAULT_LLM_PROVIDER="mock",
        DEFAULT_MODEL="test-model",
        LLM_RETRY_BASE_WAIT_SECONDS=0.0,
    )


@pytest.fixture
def mock_llm_client() -> MockLLMClient:
    """Fixture providing a deterministic MockLLMClient."""
    return MockLLMClient(default_model="test-model", simulate_latency_ms=1.0)


@pytest.fixture
async def async_client(test_settings: Settings, mock_llm_client: MockLLMClient):
    """Asynchronous HTTP test client with overridden dependencies."""
    app = create_app(settings=test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_llm_client] = lambda: mock_llm_client

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()
