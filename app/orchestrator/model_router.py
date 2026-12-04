"""
Intelligent Model Router selecting optimal models from task, complexity,
latency, context size, availability, cost, and capability signals.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from app.llm.models import DEFAULT_MODEL_CATALOG, ModelMetadata, get_model_metadata

TaskType = Literal["direct_chat", "rag_policy", "analysis", "research", "coding"]
ComplexityLevel = Literal["low", "medium", "high"]
LatencySLA = Literal["low", "normal", "relaxed"]
Capability = Literal["general", "reasoning", "coding", "tools"]
ModelTier = Literal["fast", "standard", "strong"]

_CODING_PATTERN = re.compile(
    r"\b(python|fastapi|sql|code|debug|refactor|function|class|stack\s*trace|bug|regex|algorithm|docker)\b",
    re.IGNORECASE,
)
_RESEARCH_ANALYSIS_PATTERN = re.compile(
    r"\b(analyze|analysis|compare|comparison|root\s*cause|research|evaluate|trade-?off|architecture|design|synthesize|investigate)\b",
    re.IGNORECASE,
)
_POLICY_RAG_PATTERN = re.compile(
    r"\b(policy|policies|compliance|handbook|leave|guideline|sla|contract|document|hr|security\s*rule|procedure)\b",
    re.IGNORECASE,
)


@dataclass
class RoutingContext:
    """Signals consumed by ModelRouter to make a routing decision."""

    prompt: str
    system_prompt: str | None = None
    task_type: TaskType | None = None
    latency_sla: LatencySLA = "normal"
    required_capability: Capability = "general"
    max_tokens: int = 1024
    max_cost_usd_per_1k: float | None = None
    prefer_local: bool = True
    explicit_model: str | None = None
    explicit_provider: str | None = None
    available_providers: set[str] | None = None
    available_models: set[str] | None = None


@dataclass
class RoutingDecision:
    """Result of a ModelRouter selection including rationale and extracted signals."""

    model_id: str
    provider: str
    tier: ModelTier
    task_type: str
    complexity: ComplexityLevel
    estimated_context_tokens: int
    reason: str
    signals: dict[str, Any] = field(default_factory=dict)


def classify_task_type(prompt: str) -> TaskType:
    """Zero-LLM heuristic classifier mapping prompt intent into an enterprise task type."""
    if _CODING_PATTERN.search(prompt):
        return "coding"
    if _RESEARCH_ANALYSIS_PATTERN.search(prompt):
        return "research"
    if _POLICY_RAG_PATTERN.search(prompt):
        return "rag_policy"
    return "direct_chat"


def estimate_complexity(prompt: str, task_type: TaskType) -> ComplexityLevel:
    """Estimate task complexity from prompt structure, length, and intent."""
    word_count = len(prompt.split())
    question_marks = prompt.count("?")
    has_multi_part = (
        question_marks > 1
        or "\n" in prompt
        or " and " in prompt.lower()
        or " vs " in prompt.lower()
    )

    if task_type in ("coding", "research", "analysis") and (word_count >= 12 or has_multi_part):
        return "high"
    if word_count >= 60 or (question_marks >= 2 and word_count >= 20):
        return "high"
    if task_type in ("rag_policy", "coding", "research", "analysis") or word_count >= 15:
        return "medium"
    return "low"


def estimate_context_tokens(prompt: str, system_prompt: str | None, max_tokens: int) -> int:
    """Estimate total context budget needed (input tokens + requested generation tokens)."""
    prompt_chars = len(prompt) + len(system_prompt or "")
    input_tokens = max(1, prompt_chars // 4)
    return input_tokens + max_tokens


class ModelRouter:
    """
    Signal-driven model selector balancing latency, capability, availability, and cost.
    """

    def __init__(
        self,
        default_provider: str = "ollama",
        default_model: str = "llama3.2:3b",
        fast_model: str = "llama3.2:1b",
        strong_model: str = "llama3.2:3b",
        catalog: dict[str, ModelMetadata] | None = None,
    ):
        self.default_provider = default_provider.lower()
        self.default_model = default_model
        self.fast_model = fast_model
        self.strong_model = strong_model
        self.catalog = catalog or DEFAULT_MODEL_CATALOG

    def _determine_target_tier(
        self,
        task_type: TaskType,
        complexity: ComplexityLevel,
        latency_sla: LatencySLA,
        required_capability: Capability,
    ) -> ModelTier:
        if latency_sla == "low":
            return "fast"
        if required_capability in ("coding", "reasoning") or complexity == "high":
            return "strong"
        if task_type == "direct_chat" and complexity == "low" and required_capability == "general":
            return "fast"
        if task_type in ("coding", "research", "analysis"):
            return "strong"
        return "standard"

    def _filter_candidates(
        self,
        ctx: RoutingContext,
        estimated_tokens: int,
    ) -> list[ModelMetadata]:
        candidates: list[ModelMetadata] = []
        for meta in self.catalog.values():
            if ctx.available_providers is not None and meta.provider not in ctx.available_providers:
                continue
            if ctx.available_models is not None and meta.model_id not in ctx.available_models:
                continue
            if meta.context_window < estimated_tokens:
                continue
            if ctx.required_capability == "tools" and not meta.supports_tools:
                continue
            if ctx.required_capability == "coding" and not meta.supports_coding:
                continue
            if ctx.max_cost_usd_per_1k is not None:
                worst_case_1k = max(meta.cost_per_1k_prompt_usd, meta.cost_per_1k_completion_usd)
                if worst_case_1k > ctx.max_cost_usd_per_1k:
                    continue
            candidates.append(meta)
        return candidates

    def _score_candidate(
        self,
        meta: ModelMetadata,
        target_tier: ModelTier,
        ctx: RoutingContext,
    ) -> tuple[int, int, int, int, float, int]:
        """Lower tuple sorts first (best match)."""
        tier_order = {"fast": 0, "standard": 1, "strong": 2}
        tier_distance = abs(tier_order[meta.tier] - tier_order[target_tier])

        # Prefer exact configured tier model when matching default provider
        tier_preferred_model = {
            "fast": self.fast_model,
            "standard": self.default_model,
            "strong": self.strong_model,
        }[target_tier]
        exact_config_match = 0 if meta.model_id == tier_preferred_model else 1

        local_penalty = 0 if (not ctx.prefer_local or meta.is_local) else 1
        provider_penalty = 0 if meta.provider == self.default_provider else 1
        cost_penalty = meta.cost_per_1k_prompt_usd + meta.cost_per_1k_completion_usd

        latency_penalty = (
            meta.relative_latency_rank
            if ctx.latency_sla == "low" or target_tier == "fast"
            else -meta.relative_latency_rank
            if target_tier == "strong"
            else 0
        )

        return (
            tier_distance,
            local_penalty,
            provider_penalty,
            exact_config_match,
            cost_penalty,
            latency_penalty,
        )

    def route(self, ctx: RoutingContext) -> RoutingDecision:
        """Select the best provider and model given the incoming RoutingContext."""
        task_type = ctx.task_type or classify_task_type(ctx.prompt)
        complexity = estimate_complexity(ctx.prompt, task_type)
        estimated_tokens = estimate_context_tokens(ctx.prompt, ctx.system_prompt, ctx.max_tokens)
        target_tier = self._determine_target_tier(
            task_type=task_type,
            complexity=complexity,
            latency_sla=ctx.latency_sla,
            required_capability=ctx.required_capability,
        )

        signals = {
            "latency_sla": ctx.latency_sla,
            "required_capability": ctx.required_capability,
            "prefer_local": ctx.prefer_local,
            "target_tier": target_tier,
            "estimated_context_tokens": estimated_tokens,
        }

        # 1. Honor explicit caller overrides immediately
        if ctx.explicit_model or ctx.explicit_provider:
            chosen_model = ctx.explicit_model or self.default_model
            meta = get_model_metadata(chosen_model)
            if ctx.explicit_provider:
                chosen_provider = ctx.explicit_provider
            elif self.default_provider == "mock":
                chosen_provider = "mock"
            elif meta and (
                ctx.available_providers is None or meta.provider in ctx.available_providers
            ):
                chosen_provider = meta.provider
            else:
                chosen_provider = self.default_provider
            return RoutingDecision(
                model_id=chosen_model,
                provider=chosen_provider,
                tier=meta.tier if meta else target_tier,
                task_type=task_type,
                complexity=complexity,
                estimated_context_tokens=estimated_tokens,
                reason="explicit_override",
                signals=signals,
            )

        # 2. In mock-only mode without explicit multi-model pool, stay on configured mock model
        if self.default_provider == "mock" and ctx.available_models is None:
            return RoutingDecision(
                model_id=self.default_model,
                provider="mock",
                tier=target_tier,
                task_type=task_type,
                complexity=complexity,
                estimated_context_tokens=estimated_tokens,
                reason=f"mock_mode_classified_as_{target_tier}",
                signals=signals,
            )

        # 3. Filter and rank available models across catalog
        candidates = self._filter_candidates(ctx, estimated_tokens)
        if not candidates:
            return RoutingDecision(
                model_id=self.default_model,
                provider=self.default_provider,
                tier=target_tier,
                task_type=task_type,
                complexity=complexity,
                estimated_context_tokens=estimated_tokens,
                reason="fallback_to_default_no_matching_candidates",
                signals=signals,
            )

        best = min(candidates, key=lambda m: self._score_candidate(m, target_tier, ctx))
        return RoutingDecision(
            model_id=best.model_id,
            provider=best.provider,
            tier=best.tier,
            task_type=task_type,
            complexity=complexity,
            estimated_context_tokens=estimated_tokens,
            reason=(
                f"routed_tier_{best.tier}_for_{task_type}_"
                f"complexity_{complexity}_sla_{ctx.latency_sla}"
            ),
            signals=signals,
        )
