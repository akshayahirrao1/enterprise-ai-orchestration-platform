"""
Unit tests for Phase 4 Model Router: signal-based routing, overrides,
cost/context constraints, availability filtering, and API telemetry.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.main import create_app
from app.orchestrator.model_router import (
    ModelRouter,
    RoutingContext,
    classify_task_type,
    estimate_complexity,
    estimate_context_tokens,
)


def test_task_type_classification_and_complexity():
    """Verify zero-LLM heuristics classify task types and complexity accurately."""
    assert classify_task_type("Hello, good morning!") == "direct_chat"
    assert classify_task_type("Summarize our enterprise security policy for API keys") == (
        "rag_policy"
    )
    assert classify_task_type("Write a Python function to parse JSON logs") == "coding"
    assert classify_task_type("Compare Qdrant vs pgvector architecture trade-offs") == "research"

    assert estimate_complexity("Hi", "direct_chat") == "low"
    assert estimate_complexity("What is our vacation policy?", "rag_policy") == "medium"
    assert (
        estimate_complexity(
            "Analyze our Python FastAPI service and compare PostgreSQL vs Redis latency trade-offs",
            "coding",
        )
        == "high"
    )


def test_context_token_estimation():
    """Verify context token estimation sums prompt, system prompt, and output buffer."""
    tokens = estimate_context_tokens("a" * 400, "b" * 200, max_tokens=512)
    assert tokens == 150 + 512


def test_router_selects_fast_tier_for_simple_or_low_latency():
    """Verify direct_chat and low latency_sla route to fast local model."""
    router = ModelRouter(
        default_provider="ollama",
        default_model="llama3.2:3b",
        fast_model="llama3.2:1b",
        strong_model="phi3:latest",
    )

    decision = router.route(
        RoutingContext(
            prompt="Hi there!",
            available_providers={"ollama"},
        )
    )
    assert decision.tier == "fast"
    assert decision.model_id == "llama3.2:1b"
    assert decision.provider == "ollama"

    sla_decision = router.route(
        RoutingContext(
            prompt="Analyze the complete microservices architecture and write Python code.",
            latency_sla="low",
            available_providers={"ollama"},
        )
    )
    assert sla_decision.tier == "fast"
    assert sla_decision.model_id == "llama3.2:1b"


def test_router_selects_standard_and_strong_tiers():
    """Verify rag_policy selects standard tier and coding/research select strong tier."""
    router = ModelRouter(
        default_provider="ollama",
        default_model="llama3.2:3b",
        fast_model="llama3.2:1b",
        strong_model="phi3:latest",
    )

    policy_decision = router.route(
        RoutingContext(
            prompt="What is our 2026 parental leave policy?",
            available_providers={"ollama"},
        )
    )
    assert policy_decision.task_type == "rag_policy"
    assert policy_decision.tier == "standard"
    assert policy_decision.model_id == "llama3.2:3b"

    coding_decision = router.route(
        RoutingContext(
            prompt="Write a Python FastAPI endpoint and SQL query to audit failed logins.",
            required_capability="coding",
            available_providers={"ollama"},
        )
    )
    assert coding_decision.tier == "strong"
    assert coding_decision.model_id == "phi3:latest"


def test_router_respects_context_window_and_cost_constraints():
    """Verify models with insufficient context window or high cost are filtered out."""
    router = ModelRouter(
        default_provider="ollama",
        default_model="mistral:latest",
        fast_model="gemma3:270m",
        strong_model="qwen2.5:7b",
    )

    # 40,000 tokens exceeds 32,768 context window of mistral/qwen2.5/gemma3 -> picks 128k model
    large_prompt = "word " * 40000
    decision = router.route(
        RoutingContext(
            prompt=large_prompt,
            required_capability="coding",
            available_providers={"ollama"},
        )
    )
    assert decision.model_id in ("llama3.2:3b", "llama3.2:latest", "phi3:latest")

    # Cost constraint filters out expensive gpt-4o ($0.01/1k) when openai is selected
    cheap_cloud = router.route(
        RoutingContext(
            prompt="Analyze architecture trade-offs in depth.",
            required_capability="reasoning",
            prefer_local=False,
            max_cost_usd_per_1k=0.001,
            available_providers={"openai"},
        )
    )
    assert cheap_cloud.model_id == "gpt-4o-mini"


def test_router_respects_tool_capability_and_availability():
    """Verify capability filtering excludes models without tool support."""
    router = ModelRouter(
        default_provider="ollama",
        default_model="llama3.2:3b",
        fast_model="gemma3:270m",
        strong_model="phi3:latest",
    )

    # gemma3:270m has supports_tools=False, so tools requirement must skip it
    decision = router.route(
        RoutingContext(
            prompt="Hello",
            latency_sla="low",
            required_capability="tools",
            available_providers={"ollama"},
            available_models={"gemma3:270m", "llama3.2:1b"},
        )
    )
    assert decision.model_id == "llama3.2:1b"


def test_router_falls_back_when_no_candidates_match():
    """Verify router degrades safely to default model/provider if filters match nothing."""
    router = ModelRouter(default_provider="ollama", default_model="llama3.2:3b")
    decision = router.route(
        RoutingContext(
            prompt="Hello",
            available_providers={"nonexistent-provider"},
        )
    )
    assert decision.model_id == "llama3.2:3b"
    assert decision.provider == "ollama"
    assert decision.reason == "fallback_to_default_no_matching_candidates"


@pytest.mark.asyncio
async def test_chat_endpoint_returns_routing_metadata(test_settings: Settings):
    """Verify POST /api/v1/chat includes RoutingMetadata in ChatResponse."""
    ollama_mock = MockLLMClient(default_model="llama3.2:3b")
    ollama_mock.provider_name = "ollama"

    gateway = LLMGateway(
        providers={"ollama": ollama_mock},
        default_provider="ollama",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    ollama_settings = Settings(
        APP_NAME="Test-Router",
        APP_ENV="test",
        DEBUG=True,
        DEFAULT_LLM_PROVIDER="ollama",
        DEFAULT_MODEL="llama3.2:3b",
        FAST_MODEL="llama3.2:1b",
        STRONG_MODEL="phi3:latest",
        LLM_RETRY_BASE_WAIT_SECONDS=0.0,
    )

    app = create_app(settings=ollama_settings)
    app.dependency_overrides[get_settings] = lambda: ollama_settings
    app.dependency_overrides[get_llm_gateway] = lambda: gateway

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Low-latency greeting -> routes to fast model
        r1 = await client.post("/api/v1/chat", json={"prompt": "Hello!", "latency_sla": "low"})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["model"] == "llama3.2:1b"
        assert d1["routing"]["tier"] == "fast"
        assert d1["routing"]["task_type"] == "direct_chat"

        # 2. Coding task -> routes to strong model
        r2 = await client.post(
            "/api/v1/chat",
            json={
                "prompt": "Write a Python FastAPI router and SQL query to track errors.",
                "required_capability": "coding",
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["model"] == "phi3:latest"
        assert d2["routing"]["tier"] == "strong"
        assert d2["routing"]["task_type"] == "coding"
