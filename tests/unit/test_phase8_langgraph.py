"""
Unit and API tests for Phase 8 LangGraph Workflow Engine:
state transitions, conditional routing, tool execution + RBAC, bounded critic retries,
and Mermaid topology export.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.base import LLMResult
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.main import create_app
from app.orchestrator.model_router import ModelRouter
from app.routers.rag import get_shared_vector_store
from app.tools import create_default_tool_registry
from app.vector.chunking import chunk_document
from app.vector.embeddings import DeterministicHashEmbedder
from app.vector.ingestion import parse_document
from app.vector.store import InMemoryVectorStore, VectorRecord
from app.workflows.engine import WorkflowEngine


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


@pytest.mark.asyncio
async def test_langgraph_direct_and_tool_paths():
    """Verify LangGraph routes direct chat vs calculator tool paths cleanly."""
    embedder = DeterministicHashEmbedder(dimension=128)
    store = InMemoryVectorStore()
    gateway = LLMGateway(
        providers={"mock": MockLLMClient(default_model="test-model", simulate_latency_ms=1.0)},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    engine = WorkflowEngine(
        llm_gateway=gateway,
        model_router=ModelRouter(default_provider="mock", default_model="test-model"),
        tool_registry=create_default_tool_registry(),
        embedder=embedder,
        vector_store=store,
    )

    # 1. Direct chat path
    direct_state = await engine.run(task="Hello there!", request_id="wf-direct-1")
    assert direct_state["selected_workflow"] == "direct_chat"
    assert direct_state["metadata"]["executed_nodes"] == [
        "classify_task",
        "select_workflow",
        "execute_direct",
        "critic",
    ]
    assert direct_state["critic_result"]["verdict"] == "PASS"

    # 2. Tool-assisted calculator path
    tool_state = await engine.run(task="Calculate 25 * 4 for me", request_id="wf-tool-1")
    assert tool_state["selected_workflow"] == "tool_assisted"
    assert tool_state["tool_results"][0]["tool_name"] == "calculator"
    assert tool_state["tool_results"][0]["output"]["result"] == 100.0
    assert tool_state["critic_result"]["verdict"] == "PASS"


@pytest.mark.asyncio
async def test_langgraph_enforces_tool_rbac_inside_workflow():
    """Verify USER role attempting SQL database query inside LangGraph is denied."""
    embedder = DeterministicHashEmbedder(dimension=128)
    gateway = LLMGateway(
        providers={"mock": MockLLMClient(default_model="test-model")},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    engine = WorkflowEngine(
        llm_gateway=gateway,
        model_router=ModelRouter(default_provider="mock", default_model="test-model"),
        tool_registry=create_default_tool_registry(),
        embedder=embedder,
        vector_store=InMemoryVectorStore(),
    )

    denied_state = await engine.run(
        task="Run a sql query on service_slas",
        request_id="wf-rbac-deny",
        user_id="sarah",
        role="USER",
    )
    assert denied_state["selected_workflow"] == "tool_assisted"
    assert denied_state["tool_results"][0]["success"] is False
    assert denied_state["critic_result"]["verdict"] == "FAIL"
    assert any("not authorized" in err.lower() for err in denied_state["errors"])


@pytest.mark.asyncio
async def test_langgraph_rag_critic_pass_and_bounded_retry():
    """Verify critic PASS on grounded answer and bounded retry recovery on ungrounded draft."""
    embedder = DeterministicHashEmbedder(dimension=128)
    store = await _seed_policy_store(embedder)

    class _FlakyGroundedClient(MockLLMClient):
        async def generate(self, prompt: str, **kwargs) -> LLMResult:
            self.call_count += 1
            if self.call_count == 1:
                content = "Staff qualify for unlimited rocket stipends."
            else:
                content = "Eligible employees receive 16 weeks of paid maternity leave [1]."
            return LLMResult(
                content=content,
                model="test-model",
                provider="mock",
                prompt_tokens=25,
                completion_tokens=15,
                duration_ms=1.0,
            )

    gateway = LLMGateway(
        providers={"mock": _FlakyGroundedClient()},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    engine = WorkflowEngine(
        llm_gateway=gateway,
        model_router=ModelRouter(default_provider="mock", default_model="test-model"),
        tool_registry=create_default_tool_registry(),
        embedder=embedder,
        vector_store=store,
        groundedness_threshold=0.75,
    )

    state = await engine.run(
        task="What is our 2026 maternity leave policy?",
        request_id="wf-retry-1",
        max_retries=1,
    )
    assert state["selected_workflow"] == "rag_policy"
    assert state["retry_count"] == 1
    assert state["critic_result"]["verdict"] == "PASS"
    assert state["metadata"]["executed_nodes"] == [
        "classify_task",
        "select_workflow",
        "execute_rag",
        "critic",
        "execute_rag",
        "critic",
    ]


@pytest.mark.asyncio
async def test_langgraph_stops_at_max_retries_without_infinite_loop():
    """Verify bounded critic loop terminates cleanly when max_retries is exhausted."""
    embedder = DeterministicHashEmbedder(dimension=128)
    store = await _seed_policy_store(embedder)

    class _AlwaysHallucinatingClient(MockLLMClient):
        async def generate(self, prompt: str, **kwargs) -> LLMResult:
            self.call_count += 1
            return LLMResult(
                content="Unlimited free yachts for all astronauts.",
                model="test-model",
                provider="mock",
                prompt_tokens=20,
                completion_tokens=10,
                duration_ms=1.0,
            )

    gateway = LLMGateway(
        providers={"mock": _AlwaysHallucinatingClient()},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    engine = WorkflowEngine(
        llm_gateway=gateway,
        model_router=ModelRouter(default_provider="mock", default_model="test-model"),
        tool_registry=create_default_tool_registry(),
        embedder=embedder,
        vector_store=store,
    )

    state = await engine.run(
        task="What is our maternity leave policy?",
        request_id="wf-bounded-stop",
        max_retries=2,
    )
    assert state["retry_count"] == 2
    assert state["critic_result"]["verdict"] == "FAIL"
    rag_executions = sum(1 for n in state["metadata"]["executed_nodes"] if n == "execute_rag")
    assert rag_executions == 3


@pytest.mark.asyncio
async def test_workflows_api_run_and_mermaid_graph(test_settings: Settings):
    """Verify POST /api/v1/workflows/run and GET /api/v1/workflows/graph."""
    gateway = LLMGateway(
        providers={"mock": MockLLMClient(default_model="test-model", simulate_latency_ms=1.0)},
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
        graph_resp = await client.get("/api/v1/workflows/graph")
        assert graph_resp.status_code == 200
        mermaid = graph_resp.json()["mermaid"]
        assert "classify_task" in mermaid
        assert "select_workflow" in mermaid
        assert "critic" in mermaid

        run_resp = await client.post(
            "/api/v1/workflows/run",
            headers={"X-User-Role": "USER", "X-User-ID": "sarah"},
            json={"task": "What is 150 / 3?"},
        )
        assert run_resp.status_code == 200
        data = run_resp.json()
        assert data["selected_workflow"] == "tool_assisted"
        assert data["tool_results"][0]["output"]["result"] == 50.0
        assert data["critic_result"]["verdict"] == "PASS"
        assert data["executed_nodes"] == [
            "classify_task",
            "select_workflow",
            "execute_tools",
            "critic",
        ]
