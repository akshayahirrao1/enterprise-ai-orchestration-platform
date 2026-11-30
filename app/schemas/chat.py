"""
Chat request and response schemas for Phase 1 vertical slice.
"""

from typing import Optional
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    prompt: str = Field(
        ...,
        min_length=1,
        max_length=10000,
        description="The prompt or question submitted by the user",
        examples=["What is an enterprise AI orchestrator?"],
    )
    model: Optional[str] = Field(
        default=None,
        description="Optional model identifier override. If omitted, default model is selected.",
        examples=["llama3.2:3b"],
    )
    temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
        description="Sampling temperature controlling response determinism",
    )
    max_tokens: int = Field(
        default=1024,
        ge=1,
        le=8192,
        description="Maximum generation token ceiling",
    )
    system_prompt: Optional[str] = Field(
        default=None,
        description="Optional system instruction defining the persona/role",
    )


class UsageMetadata(BaseModel):
    prompt_tokens: int = Field(default=0, description="Tokens consumed by the prompt")
    completion_tokens: int = Field(default=0, description="Tokens generated in response")
    total_tokens: int = Field(default=0, description="Total tokens consumed")
    duration_ms: float = Field(default=0.0, description="Execution duration in milliseconds")


class ChatResponse(BaseModel):
    response: str = Field(..., description="Generated text response from the model")
    model: str = Field(..., description="Model identifier that produced the response")
    provider: str = Field(..., description="Provider that executed the inference (e.g. ollama, mock)")
    usage: UsageMetadata = Field(..., description="Token and execution telemetry")
    request_id: str = Field(..., description="Unique correlation identifier for the request")
