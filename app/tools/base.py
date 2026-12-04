"""
Standard Tool Interface, Permission Roles, and Execution Result Contracts.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["ADMIN", "ENGINEER", "USER", "READ_ONLY"]
ErrorBehavior = Literal["raise", "return_error"]


@dataclass(frozen=True)
class ToolContext:
    """Caller identity and tracing context passed into every tool execution."""

    user_id: str = "anonymous"
    role: Role = "USER"
    request_id: str = "no-request-id"


class ToolDefinitionSchema(BaseModel):
    """Public metadata describing a registered tool for API discovery and LLM calling."""

    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    allowed_roles: list[str]
    timeout_seconds: float
    error_behavior: ErrorBehavior


class ToolExecutionResult(BaseModel):
    """Standardized envelope returned after executing a tool."""

    tool_name: str = Field(..., description="Name of the executed tool")
    success: bool = Field(..., description="Whether tool execution succeeded")
    output: dict[str, Any] | None = Field(
        default=None, description="Validated output payload when success=True"
    )
    error: str | None = Field(
        default=None, description="Structured error detail when success=False"
    )
    duration_ms: float = Field(default=0.0, description="Execution duration in milliseconds")
    request_id: str = Field(..., description="Request correlation ID")


class BaseTool(ABC):
    """
    Standard interface every tool in the Tool Registry must implement.
    """

    name: str
    description: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    allowed_roles: set[Role]
    timeout_seconds: float = 5.0
    error_behavior: ErrorBehavior = "return_error"

    @abstractmethod
    async def run(self, validated_input: BaseModel, context: ToolContext) -> BaseModel:
        """Execute tool logic against already-validated input and caller context."""
        pass

    def to_definition(self) -> ToolDefinitionSchema:
        """Export tool contract and schemas for API callers and agent tool-calling."""
        return ToolDefinitionSchema(
            name=self.name,
            description=self.description,
            input_schema=self.input_schema.model_json_schema(),
            output_schema=self.output_schema.model_json_schema(),
            allowed_roles=sorted(self.allowed_roles),
            timeout_seconds=self.timeout_seconds,
            error_behavior=self.error_behavior,
        )
