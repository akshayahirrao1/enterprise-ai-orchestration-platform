"""
Pydantic schemas for the Phase 9 Multi-Agent Orchestration API.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

FailureBehavior = Literal["degrade", "raise"]


class AgentSpec(BaseModel):
    """Public specification describing an agent's contract and security boundaries."""

    name: str
    responsibility: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    allowed_tools: list[str]
    allowed_roles: list[str]
    failure_behavior: FailureBehavior


class AgentListResponse(BaseModel):
    count: int
    agents: list[AgentSpec] = Field(default_factory=list)


class MultiAgentRunRequest(BaseModel):
    task: str = Field(
        ...,
        min_length=1,
        max_length=10000,
        description="Business or research task for the multi-agent pipeline",
    )
    tenant_id: str = Field(default="default", description="Tenant isolation identifier")
    max_retries: int = Field(
        default=1,
        ge=0,
        le=3,
        description="Maximum bounded retrieval retries on critic failure",
    )


class MultiAgentRunResponse(BaseModel):
    request_id: str
    answer: str
    verified: bool = False
    citations: list[dict[str, Any]] = Field(default_factory=list)
    sub_questions: list[str] = Field(default_factory=list)
    retrieved_documents: list[dict[str, Any]] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    critic_result: dict[str, Any] = Field(default_factory=dict)
    retry_count: int = 0
    executed_nodes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    duration_ms: float = 0.0


class AgentGraphResponse(BaseModel):
    mermaid: str
