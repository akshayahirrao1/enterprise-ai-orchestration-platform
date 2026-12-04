"""
Pydantic request/response schemas for the Tool Registry API.
"""

from typing import Any

from pydantic import BaseModel, Field

from app.tools.base import ToolDefinitionSchema


class ToolListResponse(BaseModel):
    role: str = Field(..., description="Caller role used to filter visible tools")
    tools: list[ToolDefinitionSchema] = Field(default_factory=list)
    count: int = Field(default=0)


class ToolExecuteRequest(BaseModel):
    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description="JSON arguments validated against the target tool's input schema",
    )
