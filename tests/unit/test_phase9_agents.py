"""
Unit and API tests for Phase 9 Multi-Agent System:
5 specialized agents (Research, Retrieval, Analysis, Critic, Finalizer), explicit specs
(responsibility, I/O schemas, tool whitelists, RBAC permissions, failure behavior),
LangGraph coordination with bounded retries, and /api/v1/agents endpoints.
"""

from typing import Any, cast

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents import (
    AgentPermissionError,
    AnalysisAgent,
    CriticAgent,
    FinalizerAgent,
    ResearchAgent,
    RetrievalAgent,
)
from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.base import LLMResult
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.main import create_app
from app.orchestrator.model_router import ModelRouter
from app.routers.rag import get_shared_vector_store
from app.tools import Role, create_default_tool_registry
from app.vector.chunking import chunk_document
from app.vector.embeddings import DeterministicHashEmbedder
from app.vector.ingestion import parse_document
from app.vector.store import InMemoryVectorStore, VectorRecord
from app.workflows.multi_agent import MultiAgentOrchestrator


class _GroundedMultiAgentLLM(MockLLMClient):
    """Deterministic stub supporting Research decomposition and grounded Analysis synthesis."""

    def __init__(self, fail_first_analysis: bool = False, always_hallucinate: bool = False) -> None:
        super().__init__(default_model="test-model", simulate_latency_ms=1.0)
        self.fail_first_analysis = fail_first_analysis
        self.always_hallucinate = always_hallucinate
        self.analysis_calls = 0

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResult:
        self.call_count += 1
        if "Break the following task" in prompt:
            content = '["paid maternity leave policy", "eligible employees duration"]'
        else:
            self.analysis_calls += 1
            if self.always_hallucinate or (self.fail_first_analysis and self.analysis_calls == 1):
                content = "All contractors automatically receive complimentary lunar shuttles."
            elif "50.0" in prompt:
                content = "Result: 50.0"
            elif "100.0" in prompt or "maternity leave" in prompt.lower():
                content = (
                    "Eligible employees receive 16 weeks of paid maternity leave [1]. Result 100.0."
                )
            else:
                content = "Grounded synthesis from authorized evidence [1]."

        return LLMResult(
            content=content,
            model="test-model",
            provider="mock",
            prompt_tokens=20,
            completion_tokens=12,
            duration_ms=1.0,
        )


async def _seed_policy_store(embedder: DeterministicHashEmbedder) -> InMemoryVectorStore:
    store = InMemoryVectorStore()
    doc = parse_document(
        source="policies/hr_2026.md",
        raw_content="# HR Policy\n\nEligible employees receive 16 weeks of paid maternity leave.",
        doc_id="hr-2026",
    )
    chunks = chunk_document(doc)
    vecs = await embedder.embed_texts([c.text for c in chunks])
    await store.upsert([VectorRecord(chunk=c, vector=v) for c, v in zip(chunks, vecs, strict=True)])
    return store


def _build_orchestrator(
    llm_client: MockLLMClient,
    embedder: DeterministicHashEmbedder,
    store: InMemoryVectorStore,
) -> MultiAgentOrchestrator:
    gateway = LLMGateway(
        providers={"mock": llm_client},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    router = ModelRouter(default_provider="mock", default_model="test-model")
    registry = create_default_tool_registry()
    return MultiAgentOrchestrator(
        research_agent=ResearchAgent(llm_gateway=gateway, model_router=router),
        retrieval_agent=RetrievalAgent(embedder=embedder, vector_store=store),
        analysis_agent=AnalysisAgent(
            llm_gateway=gateway,
            model_router=router,
            tool_registry=registry,
        ),
        critic_agent=CriticAgent(groundedness_threshold=0.75),
        finalizer_agent=FinalizerAgent(),
    )


@pytest.mark.asyncio
async def test_all_five_agents_expose_explicit_contracts():
    """Every agent must define responsibility, schemas, tools, permissions, and failure mode."""
    embedder = DeterministicHashEmbedder(dimension=128)
    orchestrator = _build_orchestrator(_GroundedMultiAgentLLM(), embedder, InMemoryVectorStore())
    specs = orchestrator.list_agent_specs()
    assert [s.name for s in specs] == [
        "research_agent",
        "retrieval_agent",
        "analysis_agent",
        "critic_agent",
        "finalizer_agent",
    ]
    for spec in specs:
        assert spec.responsibility
        assert "properties" in spec.input_schema
        assert "properties" in spec.output_schema
        assert isinstance(spec.allowed_tools, list)
        assert set(spec.allowed_roles) == {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
        assert spec.failure_behavior in {"degrade", "raise"}

    by_name = {s.name: s for s in specs}
    assert by_name["analysis_agent"].allowed_tools == [
        "calculator",
        "database_query",
        "time_date",
    ]
    assert by_name["critic_agent"].allowed_tools == []
    assert by_name["finalizer_agent"].allowed_tools == []


@pytest.mark.asyncio
async def test_agent_permissions_and_tool_whitelist_enforcement():
    """Verify agent-level tool whitelist and role RBAC block unauthorized operations."""
    embedder = DeterministicHashEmbedder(dimension=128)
    orchestrator = _build_orchestrator(_GroundedMultiAgentLLM(), embedder, InMemoryVectorStore())

    with pytest.raises(AgentPermissionError) as exc_info:
        orchestrator.analysis_agent.check_tool_permission("web_search")
    assert exc_info.value.status_code == 403

    bad_role = cast(Role, "GUEST")
    with pytest.raises(AgentPermissionError):
        orchestrator.critic_agent.check_role_permission(bad_role)

    # READ_ONLY role invoking SQL database_query inside pipeline fails RBAC safely
    denied_state = await orchestrator.run(
        task="Run a database query on service_slas",
        request_id="ma-rbac-deny",
        user_id="intern",
        role="READ_ONLY",
    )
    assert denied_state["metadata"]["verified"] is False
    assert denied_state["critic_result"]["verdict"] == "FAIL"
    assert "could not be completed safely" in denied_state["answer"].lower()
    assert any("not authorized" in e.lower() for e in denied_state["errors"])


@pytest.mark.asyncio
async def test_multi_agent_end_to_end_rag_and_tool_synthesis():
    """Verify full 5-agent execution combines RAG docs + calculator tool into cited verified answer."""
    embedder = DeterministicHashEmbedder(dimension=128)
    store = await _seed_policy_store(embedder)
    orchestrator = _build_orchestrator(_GroundedMultiAgentLLM(), embedder, store)

    final_state = await orchestrator.run(
        task="What is our 2026 maternity leave policy and what is 25 * 4?",
        request_id="ma-e2e-1",
        user_id="alice",
        role="USER",
    )

    assert final_state["metadata"]["executed_nodes"] == [
        "research_agent",
        "retrieval_agent",
        "analysis_agent",
        "critic_agent",
        "finalizer_agent",
    ]
    assert final_state["metadata"]["sub_questions"] == [
        "paid maternity leave policy",
        "eligible employees duration",
    ]
    assert len(final_state["retrieved_documents"]) >= 1
    assert final_state["tool_results"][0]["tool_name"] == "calculator"
    assert final_state["tool_results"][0]["output"]["result"] == 100.0
    assert final_state["critic_result"]["verdict"] == "PASS"
    assert final_state["metadata"]["verified"] is True
    assert len(final_state["metadata"]["citations"]) >= 1
    assert "16 weeks" in final_state["answer"]


@pytest.mark.asyncio
async def test_multi_agent_bounded_retry_recovery_and_safe_refusal():
    """Verify critic failure triggers bounded retry; exhausted retries produce safe refusal."""
    embedder = DeterministicHashEmbedder(dimension=128)
    store = await _seed_policy_store(embedder)

    # 1. Fail attempt 1 -> recover on attempt 2
    recover_orch = _build_orchestrator(
        _GroundedMultiAgentLLM(fail_first_analysis=True), embedder, store
    )
    recovered = await recover_orch.run(
        task="What is our 2026 maternity leave policy?",
        request_id="ma-retry-pass",
        max_retries=1,
    )
    assert recovered["retry_count"] == 1
    assert recovered["critic_result"]["verdict"] == "PASS"
    assert recovered["metadata"]["verified"] is True
    assert recovered["metadata"]["executed_nodes"] == [
        "research_agent",
        "retrieval_agent",
        "analysis_agent",
        "critic_agent",
        "retrieval_agent",
        "analysis_agent",
        "critic_agent",
        "finalizer_agent",
    ]

    # 2. Persistent hallucination -> bounded stop and safe refusal without citations
    refuse_orch = _build_orchestrator(
        _GroundedMultiAgentLLM(always_hallucinate=True), embedder, store
    )
    refused = await refuse_orch.run(
        task="What is our 2026 maternity leave policy?",
        request_id="ma-retry-fail",
        max_retries=1,
    )
    assert refused["retry_count"] == 1
    assert refused["critic_result"]["verdict"] == "FAIL"
    assert refused["metadata"]["verified"] is False
    assert refused["metadata"]["citations"] == []
    assert "groundedness verification threshold" in refused["answer"].lower()
    assert refused["metadata"]["executed_nodes"].count("retrieval_agent") == 2


@pytest.mark.asyncio
async def test_multi_agent_api_endpoints(test_settings: Settings):
    """Verify GET /api/v1/agents, GET /api/v1/agents/graph, and POST /api/v1/agents/run."""
    gateway = LLMGateway(
        providers={"mock": _GroundedMultiAgentLLM()},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    app = create_app(settings=test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_llm_gateway] = lambda: gateway
    app.dependency_overrides[get_shared_vector_store] = InMemoryVectorStore

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        list_resp = await client.get("/api/v1/agents")
        assert list_resp.status_code == 200
        list_data = list_resp.json()
        assert list_data["count"] == 5
        assert [a["name"] for a in list_data["agents"]] == [
            "research_agent",
            "retrieval_agent",
            "analysis_agent",
            "critic_agent",
            "finalizer_agent",
        ]

        graph_resp = await client.get("/api/v1/agents/graph")
        assert graph_resp.status_code == 200
        mermaid = graph_resp.json()["mermaid"]
        assert "research_agent" in mermaid
        assert "finalizer_agent" in mermaid

        run_resp = await client.post(
            "/api/v1/agents/run",
            headers={"X-User-Role": "USER", "X-User-ID": "sarah"},
            json={"task": "What is 150 / 3?"},
        )
        assert run_resp.status_code == 200
        run_data = run_resp.json()
        assert run_data["verified"] is True
        assert run_data["tool_results"][0]["output"]["result"] == 50.0
        assert run_data["critic_result"]["verdict"] == "PASS"
        assert run_data["executed_nodes"] == [
            "research_agent",
            "retrieval_agent",
            "analysis_agent",
            "critic_agent",
            "finalizer_agent",
        ]
