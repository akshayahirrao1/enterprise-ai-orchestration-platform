"""
Chat request and response schemas.
"""

from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    prompt: str = Field(
        ...,
        min_length=1,
        max_length=10000,
        description="The prompt or question submitted by the user",
        examples=["What is an enterprise AI orchestrator?"],
    )
    model: str | None = Field(
        default=None,
        description="Optional model identifier override. If omitted, ModelRouter selects one.",
        examples=["llama3.2:3b"],
    )
    provider: str | None = Field(
        default=None,
        description="Optional LLM provider override (e.g. ollama, openai, mock).",
        examples=["ollama"],
    )
    task_type: Literal["direct_chat", "rag_policy", "analysis", "research", "coding"] | None = (
        Field(
            default=None,
            description="Optional task type hint for model routing.",
        )
    )
    latency_sla: Literal["low", "normal", "relaxed"] = Field(
        default="normal",
        description="Latency sensitivity guiding fast vs strong model routing.",
    )
    required_capability: Literal["general", "reasoning", "coding", "tools"] = Field(
        default="general",
        description="Minimum model capability required to fulfill the task.",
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
    system_prompt: str | None = Field(
        default=None,
        description="Optional system instruction defining the persona/role",
    )


class UsageMetadata(BaseModel):
    prompt_tokens: int = Field(default=0, description="Tokens consumed by the prompt")
    completion_tokens: int = Field(default=0, description="Tokens generated in response")
    total_tokens: int = Field(default=0, description="Total tokens consumed")
    duration_ms: float = Field(default=0.0, description="Execution duration in milliseconds")
    estimated_cost_usd: float = Field(
        default=0.0, description="Estimated inference cost in USD (0.0 for local models)"
    )


class RoutingMetadata(BaseModel):
    selected_model: str = Field(..., description="Model chosen by router or caller override")
    selected_provider: str = Field(..., description="Provider chosen for execution")
    tier: Literal["fast", "standard", "strong"] = Field(..., description="Selected model tier")
    task_type: str = Field(..., description="Detected or provided task category")
    complexity: Literal["low", "medium", "high"] = Field(..., description="Estimated complexity")
    reason: str = Field(..., description="Human-readable rationale for the routing decision")


class ChatResponse(BaseModel):
    response: str = Field(..., description="Generated text response from the model")
    model: str = Field(..., description="Model identifier that produced the response")
    provider: str = Field(
        ..., description="Provider that executed the inference (e.g. ollama, openai, mock)"
    )
    usage: UsageMetadata = Field(..., description="Token and execution telemetry")
    request_id: str = Field(..., description="Unique correlation identifier for the request")
    fallback_used: bool = Field(
        default=False, description="True if primary model/provider failed and fallback succeeded"
    )
    attempts: int = Field(default=1, description="Total inference attempts made across retries")
    routing: RoutingMetadata | None = Field(
        default=None, description="Model router decision metadata and rationale"
    )
