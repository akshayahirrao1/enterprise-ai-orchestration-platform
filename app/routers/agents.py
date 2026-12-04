"""
Multi-Agent API Router exposing agent specification discovery, graph visualization, and execution.
"""

import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.agents import (
    AnalysisAgent,
    CriticAgent,
    FinalizerAgent,
    ResearchAgent,
    RetrievalAgent,
)
from app.config.settings import Settings, get_settings
from app.llm import LLMGateway, get_llm_gateway
from app.orchestrator.model_router import ModelRouter
from app.routers.chat import get_model_router
from app.schemas.agents import (
    AgentGraphResponse,
    AgentListResponse,
    MultiAgentRunRequest,
    MultiAgentRunResponse,
)
from app.services.rag import create_embedder_from_settings, get_shared_vector_store
from app.tools import Role, ToolRegistry, get_tool_registry
from app.vector.store import BaseVectorStore
from app.workflows.multi_agent import MultiAgentOrchestrator

router = APIRouter(prefix="/api/v1/agents", tags=["Multi-Agent"])


def get_multi_agent_orchestrator(
    settings: Annotated[Settings, Depends(get_settings)],
    llm_gateway: Annotated[LLMGateway, Depends(get_llm_gateway)],
    model_router: Annotated[ModelRouter, Depends(get_model_router)],
    tool_registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    vector_store: Annotated[BaseVectorStore, Depends(get_shared_vector_store)],
) -> MultiAgentOrchestrator:
    """Build the 5-agent LangGraph orchestrator wired to platform dependencies."""
    embedder = create_embedder_from_settings(settings)
    return MultiAgentOrchestrator(
        research_agent=ResearchAgent(llm_gateway=llm_gateway, model_router=model_router),
        retrieval_agent=RetrievalAgent(embedder=embedder, vector_store=vector_store),
        analysis_agent=AnalysisAgent(
            llm_gateway=llm_gateway,
            model_router=model_router,
            tool_registry=tool_registry,
        ),
        critic_agent=CriticAgent(),
        finalizer_agent=FinalizerAgent(),
    )


@router.get("", response_model=AgentListResponse, summary="List Registered Agents")
async def list_agents_endpoint(
    orchestrator: Annotated[MultiAgentOrchestrator, Depends(get_multi_agent_orchestrator)],
) -> AgentListResponse:
    """List formal specifications, permissions, tools, and failure behaviors of all agents."""
    specs = orchestrator.list_agent_specs()
    return AgentListResponse(count=len(specs), agents=specs)


@router.get("/graph", response_model=AgentGraphResponse, summary="Inspect Multi-Agent Graph")
async def get_agents_graph_endpoint(
    orchestrator: Annotated[MultiAgentOrchestrator, Depends(get_multi_agent_orchestrator)],
) -> AgentGraphResponse:
    """Return the compiled 5-agent LangGraph StateGraph in Mermaid format."""
    return AgentGraphResponse(mermaid=orchestrator.draw_mermaid())


@router.post("/run", response_model=MultiAgentRunResponse, summary="Run Multi-Agent Pipeline")
async def run_multi_agent_endpoint(
    http_request: Request,
    payload: MultiAgentRunRequest,
    orchestrator: Annotated[MultiAgentOrchestrator, Depends(get_multi_agent_orchestrator)],
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
    x_user_id: Annotated[str, Header(alias="X-User-ID")] = "anonymous",
    x_request_id: Annotated[str | None, Header(alias="X-Request-ID")] = None,
) -> MultiAgentRunResponse:
    """Execute the Research -> Retrieval -> Analysis -> Critic -> Finalizer pipeline."""
    request_id = (
        x_request_id
        or getattr(http_request.state, "request_id", None)
        or f"ma-{uuid.uuid4().hex[:12]}"
    )
    start = time.perf_counter()
    final_state = await orchestrator.run(
        task=payload.task,
        request_id=request_id,
        user_id=x_user_id,
        role=x_user_role,
        tenant_id=payload.tenant_id,
        max_retries=payload.max_retries,
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    metadata = final_state.get("metadata", {})

    return MultiAgentRunResponse(
        request_id=request_id,
        answer=final_state.get("answer", ""),
        verified=bool(metadata.get("verified", False)),
        citations=list(metadata.get("citations", [])),
        sub_questions=list(metadata.get("sub_questions", [])),
        retrieved_documents=list(final_state.get("retrieved_documents", [])),
        tool_results=list(final_state.get("tool_results", [])),
        critic_result=dict(final_state.get("critic_result", {})),
        retry_count=int(final_state.get("retry_count", 0)),
        executed_nodes=list(metadata.get("executed_nodes", [])),
        errors=list(final_state.get("errors", [])),
        duration_ms=round(elapsed_ms, 2),
    )
