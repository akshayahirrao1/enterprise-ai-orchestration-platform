"""
Benchmark comparing Single-Model Strategy vs Intelligent Model-Routing Strategy.

Measures real latency (mean, P50, P95), task success rate, token usage,
and estimated cloud-equivalent cost across a mixed enterprise workload.

Usage:
    python scripts/benchmark_model_router.py --mode ollama
    python scripts/benchmark_model_router.py --mode mock
"""

import argparse
import asyncio
import statistics
import time
from dataclasses import dataclass

from app.llm.base import BaseLLMClient
from app.llm.mock import MockLLMClient
from app.llm.models import estimate_cost_usd
from app.llm.ollama import OllamaClient
from app.orchestrator.model_router import ModelRouter, RoutingContext


@dataclass(frozen=True)
class BenchmarkCase:
    name: str
    prompt: str
    latency_sla: str
    required_capability: str
    expected_keywords: tuple[str, ...]


WORKLOAD: list[BenchmarkCase] = [
    BenchmarkCase(
        name="greeting_1",
        prompt="Say hello and state what FastAPI is in one short sentence.",
        latency_sla="low",
        required_capability="general",
        expected_keywords=("hello", "fastapi"),
    ),
    BenchmarkCase(
        name="quick_def_2",
        prompt="Define Redis in one sentence.",
        latency_sla="low",
        required_capability="general",
        expected_keywords=("redis", "memory"),
    ),
    BenchmarkCase(
        name="quick_def_3",
        prompt="What does Docker do? Answer in 15 words or less.",
        latency_sla="low",
        required_capability="general",
        expected_keywords=("container",),
    ),
    BenchmarkCase(
        name="policy_summary_4",
        prompt=(
            "Summarize three essential enterprise security policy rules for handling "
            "API keys and employee passwords in software guidelines."
        ),
        latency_sla="normal",
        required_capability="general",
        expected_keywords=("key", "password"),
    ),
    BenchmarkCase(
        name="policy_rag_5",
        prompt=(
            "Write a short company compliance guideline explaining why personally "
            "identifiable information must be redacted before logging."
        ),
        latency_sla="normal",
        required_capability="general",
        expected_keywords=("redact", "log"),
    ),
    BenchmarkCase(
        name="policy_sla_6",
        prompt=(
            "Draft a concise SLA policy statement defining a 99.9% uptime target "
            "and incident escalation window."
        ),
        latency_sla="normal",
        required_capability="general",
        expected_keywords=("uptime", "incident"),
    ),
    BenchmarkCase(
        name="coding_python_7",
        prompt=(
            "Write a Python function `is_palindrome(text: str) -> bool` that ignores "
            "case and spaces, and include a brief docstring."
        ),
        latency_sla="relaxed",
        required_capability="coding",
        expected_keywords=("def ", "is_palindrome", "return"),
    ),
    BenchmarkCase(
        name="coding_sql_8",
        prompt=(
            "Write a parameterized SQL query to count failed requests per user_id "
            "from an audit_logs table in the last 24 hours."
        ),
        latency_sla="relaxed",
        required_capability="coding",
        expected_keywords=("select", "from", "group by"),
    ),
    BenchmarkCase(
        name="architecture_analysis_9",
        prompt=(
            "Analyze the trade-offs between PostgreSQL pgvector and a dedicated Qdrant "
            "vector database for enterprise hybrid search and tenant filtering."
        ),
        latency_sla="relaxed",
        required_capability="reasoning",
        expected_keywords=("qdrant", "pgvector"),
    ),
]


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, int(round((pct / 100.0) * (len(sorted_values) - 1)))))
    return sorted_values[idx]


def evaluate_task_success(response_text: str, case: BenchmarkCase, mode: str) -> bool:
    if not response_text or not response_text.strip():
        return False
    if mode == "mock":
        return True
    lowered = response_text.lower()
    return any(kw.lower() in lowered for kw in case.expected_keywords)


async def run_strategy(
    name: str,
    client: BaseLLMClient,
    router: ModelRouter | None,
    fixed_model: str | None,
    mode: str,
    available_models: set[str] | None,
) -> dict:
    latencies_ms: list[float] = []
    prompt_tokens = 0
    completion_tokens = 0
    successes = 0
    model_counts: dict[str, int] = {}
    cloud_equiv_cost_usd = 0.0

    for case in WORKLOAD:
        if router is not None:
            decision = router.route(
                RoutingContext(
                    prompt=case.prompt,
                    latency_sla=case.latency_sla,  # type: ignore[arg-type]
                    required_capability=case.required_capability,  # type: ignore[arg-type]
                    max_tokens=256,
                    available_providers={"ollama"} if mode == "ollama" else {"mock"},
                    available_models=available_models,
                )
            )
            chosen_model = decision.model_id
            chosen_tier = decision.tier
        else:
            assert fixed_model is not None
            chosen_model = fixed_model
            chosen_tier = "strong"

        model_counts[chosen_model] = model_counts.get(chosen_model, 0) + 1

        t0 = time.perf_counter()
        try:
            res = await client.generate(
                prompt=case.prompt,
                model=chosen_model,
                temperature=0.2,
                max_tokens=256,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)
            prompt_tokens += res.prompt_tokens
            completion_tokens += res.completion_tokens
            if evaluate_task_success(res.content, case, mode):
                successes += 1

            # Track cloud-equivalent cost if fast/standard used gpt-4o-mini and strong used gpt-4o
            equiv_cloud_model = "gpt-4o" if chosen_tier == "strong" else "gpt-4o-mini"
            cloud_equiv_cost_usd += estimate_cost_usd(
                equiv_cloud_model, res.prompt_tokens, res.completion_tokens
            )
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)
            print(f"[{name}] Error on {case.name} ({chosen_model}): {exc}")

    sorted_lat = sorted(latencies_ms)
    return {
        "strategy": name,
        "cases": len(WORKLOAD),
        "successes": successes,
        "success_rate_pct": round((successes / len(WORKLOAD)) * 100.0, 1),
        "mean_latency_ms": round(statistics.mean(sorted_lat), 2),
        "p50_latency_ms": round(percentile(sorted_lat, 50), 2),
        "p95_latency_ms": round(percentile(sorted_lat, 95), 2),
        "total_duration_s": round(sum(latencies_ms) / 1000.0, 2),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "local_cost_usd": 0.0,
        "cloud_equiv_cost_usd": round(cloud_equiv_cost_usd, 6),
        "model_distribution": model_counts,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Single-Model vs Model-Routing Strategy")
    parser.add_argument("--mode", choices=["ollama", "mock"], default="ollama")
    parser.add_argument("--ollama-url", default="http://localhost:11434")
    args = parser.parse_args()

    if args.mode == "ollama":
        client: BaseLLMClient = OllamaClient(
            base_url=args.ollama_url,
            default_model="llama3.2:latest",
            timeout_seconds=120.0,
        )
        healthy = await client.health_check()
        if not healthy:
            raise RuntimeError(
                f"Ollama is not reachable at {args.ollama_url}. "
                "Start Ollama or run with --mode mock."
            )
        available_models = {"llama3.2:1b", "llama3.2:latest", "phi3:latest"}
        single_model = "phi3:latest"
        router = ModelRouter(
            default_provider="ollama",
            default_model="llama3.2:latest",
            fast_model="llama3.2:1b",
            strong_model="phi3:latest",
        )
        # Warm up each model once so cold-load disk time does not skew latency
        print("Warming up Ollama models...")
        for m in sorted(available_models):
            await client.generate(prompt="Hi", model=m, max_tokens=8)
    else:
        client = MockLLMClient(default_model="mock-model", simulate_latency_ms=5.0)
        available_models = {"mock-model"}
        single_model = "mock-model"
        router = ModelRouter(
            default_provider="mock",
            default_model="mock-model",
            fast_model="mock-model",
            strong_model="mock-model",
        )

    print(f"Running Single-Model benchmark ({single_model})...")
    single_stats = await run_strategy(
        name=f"Single-Model ({single_model})",
        client=client,
        router=None,
        fixed_model=single_model,
        mode=args.mode,
        available_models=available_models,
    )

    print("Running Model-Routing benchmark...")
    routed_stats = await run_strategy(
        name="Model-Routing Strategy",
        client=client,
        router=router,
        fixed_model=None,
        mode=args.mode,
        available_models=available_models,
    )

    print("\n=== BENCHMARK RESULTS ===")
    for stats in (single_stats, routed_stats):
        print(stats)


if __name__ == "__main__":
    asyncio.run(main())
