"""
Unit tests for BaseLLMClient implementations: MockLLMClient and OllamaClient.
"""

import pytest

from app.config.settings import Settings
from app.exceptions.handlers import LLMProviderError, LLMTimeoutError
from app.llm import get_llm_client
from app.llm.mock import MockLLMClient
from app.llm.ollama import OllamaClient


@pytest.mark.asyncio
async def test_mock_llm_client_generate():
    """Verify MockLLMClient produces deterministic output and token counts."""
    client = MockLLMClient(default_model="mock-v1", simulate_latency_ms=5.0)
    result = await client.generate(prompt="Hello, world!", temperature=0.7)

    assert result.content == "[mock-v1] Response to: 'Hello, world!'"
    assert result.model == "mock-v1"
    assert result.provider == "mock"
    assert result.prompt_tokens > 0
    assert result.completion_tokens > 0
    assert result.duration_ms >= 5.0


@pytest.mark.asyncio
async def test_mock_llm_client_model_override():
    """Verify client respects model identifier override."""
    client = MockLLMClient(default_model="mock-v1")
    result = await client.generate(prompt="Test", model="custom-model")
    assert result.model == "custom-model"
    assert "[custom-model]" in result.content


@pytest.mark.asyncio
async def test_mock_llm_client_system_prompt():
    """Verify client includes system prompt in output."""
    client = MockLLMClient()
    result = await client.generate(prompt="Hi", system_prompt="You are a helpful assistant")
    assert "System: You are a helpful assistant" in result.content


@pytest.mark.asyncio
async def test_mock_llm_client_timeout_simulation():
    """Verify MockLLMClient correctly raises LLMTimeoutError on simulated timeout."""
    client = MockLLMClient(simulate_error="timeout")
    with pytest.raises(LLMTimeoutError):
        await client.generate(prompt="Trigger timeout")


@pytest.mark.asyncio
async def test_mock_llm_client_error_simulation():
    """Verify MockLLMClient correctly raises LLMProviderError on simulated failure."""
    client = MockLLMClient(simulate_error="Connection refused")
    with pytest.raises(LLMProviderError) as exc_info:
        await client.generate(prompt="Trigger error")
    assert "Connection refused" in str(exc_info.value)


@pytest.mark.asyncio
async def test_ollama_client_initialization():
    """Verify OllamaClient initializes with correct parameters."""
    client = OllamaClient(
        base_url="http://localhost:11434/",
        default_model="llama3.2:3b",
        timeout_seconds=45.0,
    )
    assert client.base_url == "http://localhost:11434"
    assert client.default_model == "llama3.2:3b"
    assert client.timeout_seconds == 45.0


def test_get_llm_client_factory():
    """Verify get_llm_client factory returns appropriate client based on settings."""
    mock_settings = Settings(DEFAULT_LLM_PROVIDER="mock")
    client1 = get_llm_client(mock_settings)
    assert isinstance(client1, MockLLMClient)

    ollama_settings = Settings(DEFAULT_LLM_PROVIDER="ollama")
    client2 = get_llm_client(ollama_settings)
    assert isinstance(client2, OllamaClient)
