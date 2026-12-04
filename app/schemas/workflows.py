"""
Pydantic schemas for the LangGraph Workflow Engine API.
"""

from typing import Any

from pydantic import BaseModel, Field


class WorkflowRunRequest(BaseModel):
    task: str = Field(..., min_length=1, max_length=10000, description="Business task to execute")
    tenant_id: str = Field(default="default", description="Tenant isolation identifier")
    max_retries: int = Field(
        default=1, ge=0, le=3, description="Bounded critic retry ceiling for RAG workflows"
    )


class WorkflowRunResponse(BaseModel):
    request_id: str
    task_type: str
    selected_workflow: str
    selected_model: str
    selected_provider: str
    answer: str
    retrieved_documents: list[dict[str, Any]] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    critic_result: dict[str, Any] = Field(default_factory=dict)
    retry_count: int = 0
    executed_nodes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    duration_ms: float = 0.0


class WorkflowGraphResponse(BaseModel):
    mermaid: str
