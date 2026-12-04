"""
LangGraph Workflow API Router exposing stateful workflow execution and topology graph.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.gateway import LLMGateway
from app.orchestrator.model_router import ModelRouter
from app.routers.chat import get_model_router
from app.schemas.workflows import WorkflowGraphResponse, WorkflowRunRequest, WorkflowRunResponse
from app.services.rag import create_embedder_from_settings, get_shared_vector_store
from app.tools import Role, ToolRegistry, get_tool_registry
from app.vector.store import BaseVectorStore
from app.workflows.engine import WorkflowEngine

router = APIRouter(prefix="/api/v1/workflows", tags=["Workflows"])


def get_workflow_engine(
    settings: Annotated[Settings, Depends(get_settings)],
    llm_gateway: Annotated[LLMGateway, Depends(get_llm_gateway)],
    model_router: Annotated[ModelRouter, Depends(get_model_router)],
    tool_registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    vector_store: Annotated[BaseVectorStore, Depends(get_shared_vector_store)],
) -> WorkflowEngine:
    """Dependency provider for the compiled LangGraph WorkflowEngine."""
    return WorkflowEngine(
        llm_gateway=llm_gateway,
        model_router=model_router,
        tool_registry=tool_registry,
        embedder=create_embedder_from_settings(settings),
        vector_store=vector_store,
    )


@router.post("/run", response_model=WorkflowRunResponse, summary="Execute LangGraph Workflow")
async def run_workflow_endpoint(
    http_request: Request,
    payload: WorkflowRunRequest,
    engine: Annotated[WorkflowEngine, Depends(get_workflow_engine)],
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
    x_user_id: Annotated[str, Header(alias="X-User-ID")] = "anonymous",
    x_request_id: Annotated[str | None, Header(alias="X-Request-ID")] = None,
) -> WorkflowRunResponse:
    """Run a business task through the LangGraph state machine."""
    request_id = (
        x_request_id
        or getattr(http_request.state, "request_id", None)
        or f"req-{uuid.uuid4().hex[:12]}"
    )
    final_state = await engine.run(
        task=payload.task,
        request_id=request_id,
        user_id=x_user_id,
        role=x_user_role,
        tenant_id=payload.tenant_id,
        max_retries=payload.max_retries,
    )
    meta = final_state.get("metadata", {})
    return WorkflowRunResponse(
        request_id=request_id,
        task_type=final_state.get("task_type", "direct_chat"),
        selected_workflow=final_state.get("selected_workflow", "direct_chat"),
        selected_model=final_state.get("selected_model", ""),
        selected_provider=final_state.get("selected_provider", ""),
        answer=final_state.get("answer", ""),
        retrieved_documents=final_state.get("retrieved_documents", []),
        tool_results=final_state.get("tool_results", []),
        critic_result=final_state.get("critic_result", {}),
        retry_count=final_state.get("retry_count", 0),
        executed_nodes=meta.get("executed_nodes", []),
        errors=final_state.get("errors", []),
        duration_ms=meta.get("duration_ms", 0.0),
    )


@router.get(
    "/graph", response_model=WorkflowGraphResponse, summary="Get LangGraph Mermaid Topology"
)
async def get_workflow_graph_endpoint(
    engine: Annotated[WorkflowEngine, Depends(get_workflow_engine)],
) -> WorkflowGraphResponse:
    """Return the compiled LangGraph workflow diagram in Mermaid syntax."""
    return WorkflowGraphResponse(mermaid=engine.draw_mermaid())
