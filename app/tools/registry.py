"""
Central Tool Registry enforcing selection, RBAC permissions, schema validation,
timeout isolation, and structured error handling.
"""

import asyncio
import logging
import time
from typing import Any

from pydantic import ValidationError

from app.exceptions.handlers import (
    ToolExecutionError,
    ToolNotFoundError,
    ToolPermissionError,
    ToolTimeoutError,
    ToolValidationError,
)
from app.tools.base import BaseTool, Role, ToolContext, ToolDefinitionSchema, ToolExecutionResult

logger = logging.getLogger("enterprise-ai-orchestrator.tools")


class ToolRegistry:
    """
    Registry managing tool registration, role-filtered discovery, and sandboxed execution.

    Flow:
        Tool Registry -> Tool Selection -> Permission Check -> Tool Execution -> Result
    """

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        """Register a tool instance by unique name."""
        if not tool.name or not tool.name.strip():
            raise ValueError("Tool name must not be empty.")
        self._tools[tool.name] = tool

    def get(self, tool_name: str) -> BaseTool:
        """Step 1 — Tool Selection: retrieve a registered tool or raise ToolNotFoundError."""
        tool = self._tools.get(tool_name)
        if tool is None:
            raise ToolNotFoundError(tool_name)
        return tool

    def list_tools(self, role: Role | None = None) -> list[ToolDefinitionSchema]:
        """List tool definitions, optionally filtered to those allowed for the given role."""
        definitions: list[ToolDefinitionSchema] = []
        for tool in self._tools.values():
            if role is None or role in tool.allowed_roles:
                definitions.append(tool.to_definition())
        return sorted(definitions, key=lambda item: item.name)

    @staticmethod
    def check_permission(tool: BaseTool, context: ToolContext) -> None:
        """Step 2 — Permission Check: backend-enforced RBAC authorization."""
        if context.role not in tool.allowed_roles:
            logger.warning(
                f"[{context.request_id}] Permission denied for user='{context.user_id}' "
                f"role='{context.role}' on tool='{tool.name}'"
            )
            raise ToolPermissionError(tool_name=tool.name, role=context.role)

    async def execute(
        self,
        tool_name: str,
        raw_arguments: dict[str, Any],
        context: ToolContext,
    ) -> ToolExecutionResult:
        """
        Execute a registered tool with permission enforcement, input/output validation,
        timeout protection, and configured error behavior.
        """
        start_time = time.perf_counter()

        # 1. Tool Selection
        tool = self.get(tool_name)

        # 2. Backend Permission Check (never delegated to LLM)
        self.check_permission(tool, context)

        # 3. Input Schema Validation
        try:
            validated_input = tool.input_schema.model_validate(raw_arguments)
        except ValidationError as exc:
            raise ToolValidationError(tool_name=tool.name, detail=str(exc)) from exc

        # 4. Bounded Execution with Timeout
        try:
            raw_output = await asyncio.wait_for(
                tool.run(validated_input, context),
                timeout=tool.timeout_seconds,
            )
            validated_output = tool.output_schema.model_validate(raw_output)
        except TimeoutError as exc:
            duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
            logger.error(
                f"[{context.request_id}] Tool '{tool.name}' timed out after {tool.timeout_seconds}s"
            )
            if tool.error_behavior == "raise":
                raise ToolTimeoutError(
                    tool_name=tool.name, timeout_seconds=tool.timeout_seconds
                ) from exc
            return ToolExecutionResult(
                tool_name=tool.name,
                success=False,
                output=None,
                error=f"Tool '{tool.name}' timed out after {tool.timeout_seconds}s.",
                duration_ms=duration_ms,
                request_id=context.request_id,
            )
        except ToolValidationError:
            raise
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
            logger.error(f"[{context.request_id}] Tool '{tool.name}' failed: {exc}")
            if tool.error_behavior == "raise":
                raise ToolExecutionError(tool_name=tool.name, detail=str(exc)) from exc
            return ToolExecutionResult(
                tool_name=tool.name,
                success=False,
                output=None,
                error=str(exc),
                duration_ms=duration_ms,
                request_id=context.request_id,
            )

        # 5. Return Standardized Result
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        return ToolExecutionResult(
            tool_name=tool.name,
            success=True,
            output=validated_output.model_dump(),
            error=None,
            duration_ms=duration_ms,
            request_id=context.request_id,
        )
