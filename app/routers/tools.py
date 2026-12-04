"""
Tool Registry API Router exposing role-filtered tool discovery and sandboxed execution.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.schemas.tools import ToolExecuteRequest, ToolListResponse
from app.tools import Role, ToolContext, ToolExecutionResult, ToolRegistry, get_tool_registry

router = APIRouter(prefix="/api/v1/tools", tags=["Tools"])


@router.get("", response_model=ToolListResponse, summary="List Authorized Tools")
async def list_tools_endpoint(
    tool_registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
) -> ToolListResponse:
    """List tool schemas available to the caller's RBAC role."""
    tools = tool_registry.list_tools(role=x_user_role)
    return ToolListResponse(role=x_user_role, tools=tools, count=len(tools))


@router.post(
    "/{tool_name}/execute",
    response_model=ToolExecutionResult,
    summary="Execute Registered Tool",
)
async def execute_tool_endpoint(
    http_request: Request,
    tool_name: str,
    payload: ToolExecuteRequest,
    tool_registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
    x_user_id: Annotated[str, Header(alias="X-User-ID")] = "anonymous",
    x_request_id: Annotated[str | None, Header(alias="X-Request-ID")] = None,
) -> ToolExecutionResult:
    """
    Execute a registered tool after verifying RBAC permissions, schema, and timeout bounds.
    """
    request_id = (
        x_request_id
        or getattr(http_request.state, "request_id", None)
        or f"req-{uuid.uuid4().hex[:12]}"
    )
    context = ToolContext(user_id=x_user_id, role=x_user_role, request_id=request_id)
    return await tool_registry.execute(
        tool_name=tool_name,
        raw_arguments=payload.arguments,
        context=context,
    )
