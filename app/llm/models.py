"""
Model Metadata Catalog and Cost Estimation Utilities.
"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ModelMetadata:
    """Metadata describing model capabilities, context limits, and pricing."""

    model_id: str
    provider: str
    tier: Literal["fast", "standard", "strong"]
    context_window: int
    cost_per_1k_prompt_usd: float = 0.0
    cost_per_1k_completion_usd: float = 0.0
    supports_tools: bool = True
    supports_coding: bool = True
    is_local: bool = True
    relative_latency_rank: int = 2  # 1=ultra-fast, 2=balanced, 3=heavier


DEFAULT_MODEL_CATALOG: dict[str, ModelMetadata] = {
    "gemma3:270m": ModelMetadata(
        model_id="gemma3:270m",
        provider="ollama",
        tier="fast",
        context_window=32_768,
        supports_tools=False,
        supports_coding=False,
        is_local=True,
        relative_latency_rank=1,
    ),
    "llama3.2:1b": ModelMetadata(
        model_id="llama3.2:1b",
        provider="ollama",
        tier="fast",
        context_window=128_000,
        supports_tools=True,
        supports_coding=False,
        is_local=True,
        relative_latency_rank=1,
    ),
    "llama3.2:3b": ModelMetadata(
        model_id="llama3.2:3b",
        provider="ollama",
        tier="standard",
        context_window=128_000,
        supports_tools=True,
        supports_coding=True,
        is_local=True,
        relative_latency_rank=2,
    ),
    "llama3.2:latest": ModelMetadata(
        model_id="llama3.2:latest",
        provider="ollama",
        tier="standard",
        context_window=128_000,
        supports_tools=True,
        supports_coding=True,
        is_local=True,
        relative_latency_rank=2,
    ),
    "phi3:latest": ModelMetadata(
        model_id="phi3:latest",
        provider="ollama",
        tier="strong",
        context_window=128_000,
        supports_tools=True,
        supports_coding=True,
        is_local=True,
        relative_latency_rank=3,
    ),
    "mistral:latest": ModelMetadata(
        model_id="mistral:latest",
        provider="ollama",
        tier="standard",
        context_window=32_768,
        supports_tools=True,
        supports_coding=True,
        is_local=True,
        relative_latency_rank=2,
    ),
    "qwen2.5:7b": ModelMetadata(
        model_id="qwen2.5:7b",
        provider="ollama",
        tier="strong",
        context_window=32_768,
        supports_tools=True,
        supports_coding=True,
        is_local=True,
        relative_latency_rank=3,
    ),
    "gpt-4o-mini": ModelMetadata(
        model_id="gpt-4o-mini",
        provider="openai",
        tier="fast",
        context_window=128_000,
        cost_per_1k_prompt_usd=0.00015,
        cost_per_1k_completion_usd=0.0006,
        supports_tools=True,
        supports_coding=True,
        is_local=False,
        relative_latency_rank=1,
    ),
    "gpt-4o": ModelMetadata(
        model_id="gpt-4o",
        provider="openai",
        tier="strong",
        context_window=128_000,
        cost_per_1k_prompt_usd=0.0025,
        cost_per_1k_completion_usd=0.01,
        supports_tools=True,
        supports_coding=True,
        is_local=False,
        relative_latency_rank=3,
    ),
    "mock-model": ModelMetadata(
        model_id="mock-model",
        provider="mock",
        tier="fast",
        context_window=128_000,
        is_local=True,
        relative_latency_rank=1,
    ),
    "test-model": ModelMetadata(
        model_id="test-model",
        provider="mock",
        tier="fast",
        context_window=128_000,
        is_local=True,
        relative_latency_rank=1,
    ),
}


def get_model_metadata(model_id: str) -> ModelMetadata | None:
    """Return catalog metadata for a known model ID, or None if unregistered."""
    return DEFAULT_MODEL_CATALOG.get(model_id)


def estimate_cost_usd(model_id: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Calculate estimated USD inference cost from catalog pricing (0.0 for local models)."""
    metadata = get_model_metadata(model_id)
    if metadata is None:
        return 0.0
    prompt_cost = (prompt_tokens / 1000.0) * metadata.cost_per_1k_prompt_usd
    completion_cost = (completion_tokens / 1000.0) * metadata.cost_per_1k_completion_usd
    return round(prompt_cost + completion_cost, 8)
