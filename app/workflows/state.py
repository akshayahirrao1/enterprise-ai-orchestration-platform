"""
Explicit, Minimal LangGraph Workflow State Schema.
"""

from operator import add
from typing import Annotated, Any, Literal, TypedDict

from app.tools.base import Role

WorkflowRoute = Literal["direct_chat", "rag_policy", "tool_assisted"]


class WorkflowState(TypedDict, total=False):
    """Typed state passed across all LangGraph workflow nodes."""

    # Correlation & Identity
    request_id: str
    user_id: str
    role: Role
    tenant_id: str

    # Task & Routing
    task: str
    task_type: str
    selected_workflow: WorkflowRoute
    selected_model: str
    selected_provider: str

    # Conversation & Execution Artifacts
    messages: Annotated[list[dict[str, str]], add]
    retrieved_documents: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]

    # Output & Critic Verification
    answer: str
    critic_result: dict[str, Any]
    retry_count: int
    max_retries: int
    errors: list[str]
    metadata: dict[str, Any]
