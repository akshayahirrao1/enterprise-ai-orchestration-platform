"""
Standardized Multi-Agent Contract: Responsibility, Typed I/O, Tools, Permissions, and Failure Behavior.
"""

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel

from app.exceptions.handlers import AppBaseException
from app.schemas.agents import AgentSpec, FailureBehavior
from app.tools.base import Role
from app.workflows.state import WorkflowState


class AgentPermissionError(AppBaseException):
    """Raised when a caller role or tool request violates an agent's permissions."""

    def __init__(self, agent_name: str, detail: str) -> None:
        super().__init__(
            f"Agent '{agent_name}' permission denied: {detail}",
            status_code=403,
            details={"agent_name": agent_name},
        )


class BaseAgent(ABC):
    """
    Base class enforced across all specialized agents (Research, Retrieval, Analysis, Critic, Finalizer).
    """

    name: str
    responsibility: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    allowed_tools: set[str]
    allowed_roles: set[Role]
    failure_behavior: FailureBehavior = "degrade"

    def check_role_permission(self, role: Role) -> None:
        """Verify caller role is permitted to invoke this agent."""
        if role not in self.allowed_roles:
            raise AgentPermissionError(
                self.name, f"role '{role}' is not in {sorted(self.allowed_roles)}"
            )

    def check_tool_permission(self, tool_name: str) -> None:
        """Verify the agent itself is whitelisted to invoke a specific tool."""
        if tool_name not in self.allowed_tools:
            raise AgentPermissionError(
                self.name,
                f"tool '{tool_name}' is not whitelisted for this agent",
            )

    @staticmethod
    def append_trace(state: WorkflowState, node_name: str) -> dict[str, Any]:
        """Record agent execution order inside workflow state metadata."""
        meta = dict(state.get("metadata", {}))
        executed = list(meta.get("executed_nodes", []))
        executed.append(node_name)
        meta["executed_nodes"] = executed
        return meta

    def spec(self) -> AgentSpec:
        """Export structured agent metadata for discovery and governance."""
        return AgentSpec(
            name=self.name,
            responsibility=self.responsibility,
            input_schema=self.input_schema.model_json_schema(),
            output_schema=self.output_schema.model_json_schema(),
            allowed_tools=sorted(self.allowed_tools),
            allowed_roles=sorted(self.allowed_roles),
            failure_behavior=self.failure_behavior,
        )

    @abstractmethod
    async def execute(self, state: WorkflowState) -> dict[str, Any]:
        """Execute the agent's responsibility against WorkflowState and return state updates."""
        pass
