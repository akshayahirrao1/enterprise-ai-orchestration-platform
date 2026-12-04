"""
Thread-safe In-Process Metrics Registry with Prometheus 0.0.4 Exposition Format.
"""

import threading
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

_LATENCY_BUCKETS_MS: tuple[float, ...] = (
    5.0,
    10.0,
    25.0,
    50.0,
    100.0,
    250.0,
    500.0,
    1000.0,
    2500.0,
    5000.0,
)

_METRIC_METADATA: dict[str, tuple[str, str]] = {
    "http_requests_total": ("counter", "Total HTTP requests processed."),
    "http_request_duration_ms": ("histogram", "HTTP request latency in milliseconds."),
    "llm_requests_total": ("counter", "Total LLM inference calls by provider, model, and status."),
    "llm_tokens_total": (
        "counter",
        "Total LLM tokens consumed by provider, model, and token_type.",
    ),
    "llm_estimated_cost_usd_total": ("counter", "Cumulative estimated LLM spend in USD."),
    "llm_fallback_total": ("counter", "Total LLM gateway fallback activations."),
    "llm_latency_ms": ("histogram", "LLM generation latency in milliseconds."),
    "tool_executions_total": ("counter", "Total tool executions by tool_name, role, and status."),
    "rag_retrievals_total": ("counter", "Total RAG queries by mode, grounded flag, and role."),
}


@dataclass
class _HistogramState:
    count: int = 0
    total_sum: float = 0.0
    bucket_counts: dict[float, int] = field(
        default_factory=lambda: dict.fromkeys(_LATENCY_BUCKETS_MS, 0)
    )


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    joined = ",".join(f'{k}="{_escape_label(v)}"' for k, v in labels)
    return f"{{{joined}}}"


class MetricsRegistry:
    """Thread-safe metrics collector supporting counters, histograms, JSON snapshots, and /metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(dict)
        self._histograms: dict[str, dict[tuple[tuple[str, str], ...], _HistogramState]] = (
            defaultdict(dict)
        )

    @staticmethod
    def _freeze_labels(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
        if not labels:
            return ()
        return tuple(sorted((str(k), str(v)) for k, v in labels.items()))

    def inc(
        self,
        name: str,
        value: float = 1.0,
        labels: dict[str, str] | None = None,
    ) -> None:
        """Increment a counter metric."""
        frozen = self._freeze_labels(labels)
        with self._lock:
            series = self._counters[name]
            series[frozen] = series.get(frozen, 0.0) + value

    def observe(
        self,
        name: str,
        value: float,
        labels: dict[str, str] | None = None,
    ) -> None:
        """Record a continuous observation (e.g., latency in ms) into a histogram."""
        frozen = self._freeze_labels(labels)
        with self._lock:
            series = self._histograms[name]
            state = series.get(frozen)
            if state is None:
                state = _HistogramState()
                series[frozen] = state
            state.count += 1
            state.total_sum += float(value)
            for upper in _LATENCY_BUCKETS_MS:
                if value <= upper:
                    state.bucket_counts[upper] += 1

    def snapshot(self) -> dict[str, Any]:
        """Return structured JSON telemetry for API inspection and dashboards."""
        with self._lock:
            counters_out: dict[str, list[dict[str, Any]]] = {}
            for name, series in sorted(self._counters.items()):
                counters_out[name] = [
                    {"labels": dict(lbls), "value": round(val, 6)}
                    for lbls, val in sorted(series.items())
                ]

            histograms_out: dict[str, list[dict[str, Any]]] = {}
            for name, series in sorted(self._histograms.items()):
                histograms_out[name] = [
                    {
                        "labels": dict(lbls),
                        "count": st.count,
                        "sum": round(st.total_sum, 4),
                        "avg": round(st.total_sum / st.count, 4) if st.count else 0.0,
                    }
                    for lbls, st in sorted(series.items())
                ]
        return {"counters": counters_out, "histograms": histograms_out}

    def render_prometheus(self) -> str:
        """Export all recorded metrics in Prometheus 0.0.4 text exposition format."""
        lines: list[str] = []
        with self._lock:
            for name in sorted(self._counters.keys()):
                mtype, help_text = _METRIC_METADATA.get(name, ("counter", name))
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {mtype}")
                for lbls, val in sorted(self._counters[name].items()):
                    lines.append(f"{name}{_format_labels(lbls)} {round(val, 6)}")

            for name in sorted(self._histograms.keys()):
                mtype, help_text = _METRIC_METADATA.get(name, ("histogram", name))
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {mtype}")
                for lbls, st in sorted(self._histograms[name].items()):
                    for upper in _LATENCY_BUCKETS_MS:
                        b_lbls = tuple(sorted((*lbls, ("le", str(upper)))))
                        lines.append(
                            f"{name}_bucket{_format_labels(b_lbls)} {st.bucket_counts[upper]}"
                        )
                    inf_lbls = tuple(sorted((*lbls, ("le", "+Inf"))))
                    lines.append(f"{name}_bucket{_format_labels(inf_lbls)} {st.count}")
                    lbl_str = _format_labels(lbls)
                    lines.append(f"{name}_sum{lbl_str} {round(st.total_sum, 4)}")
                    lines.append(f"{name}_count{lbl_str} {st.count}")

        return "\n".join(lines) + ("\n" if lines else "")

    def reset(self) -> None:
        """Clear all recorded metrics (intended for unit test isolation)."""
        with self._lock:
            self._counters.clear()
            self._histograms.clear()


@lru_cache(maxsize=1)
def get_metrics_registry() -> MetricsRegistry:
    """Return shared singleton MetricsRegistry."""
    return MetricsRegistry()
