"""
Lightweight In-Process Distributed Span Tracer compatible with W3C Trace Context.
"""

import threading
import time
from collections import OrderedDict, deque
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, Field

from app.observability.context import (
    bind_context,
    get_context,
    new_span_id,
    new_trace_id,
    reset_context,
)


class SpanRecord(BaseModel):
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    name: str
    kind: str = "internal"
    start_time: str
    end_time: str
    duration_ms: float
    status: str = "ok"
    error: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class SpanHandle:
    """Mutable handle passed to `with tracer.start_span(...) as span:` blocks."""

    def __init__(self, attributes: dict[str, Any] | None = None) -> None:
        self.attributes: dict[str, Any] = dict(attributes or {})

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value


class Tracer:
    """Records parent-child span trees per trace_id in a bounded ring buffer."""

    def __init__(self, max_spans: int = 1000) -> None:
        self._lock = threading.Lock()
        self._spans: deque[SpanRecord] = deque(maxlen=max_spans)

    @contextmanager
    def start_span(
        self,
        name: str,
        *,
        kind: str = "internal",
        trace_id: str | None = None,
        parent_span_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[SpanHandle]:
        """Context manager creating and recording a trace span."""
        ctx = get_context()
        active_trace = trace_id or ctx.get("trace_id") or new_trace_id()
        active_parent = (
            parent_span_id if parent_span_id is not None else (ctx.get("span_id") or None)
        )
        span_id = new_span_id()

        handle = SpanHandle(attributes=attributes)
        tokens = bind_context(trace_id=active_trace, span_id=span_id)
        start_dt = datetime.now(UTC)
        t0 = time.perf_counter()
        status = "ok"
        error_msg: str | None = None

        try:
            yield handle
        except Exception as exc:
            status = "error"
            error_msg = str(exc)
            raise
        finally:
            duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            end_dt = datetime.now(UTC)
            reset_context(tokens)
            record = SpanRecord(
                trace_id=active_trace,
                span_id=span_id,
                parent_span_id=active_parent,
                name=name,
                kind=kind,
                start_time=start_dt.isoformat(),
                end_time=end_dt.isoformat(),
                duration_ms=duration_ms,
                status=status,
                error=error_msg,
                attributes=handle.attributes,
            )
            with self._lock:
                self._spans.append(record)

    def get_trace(self, trace_id: str) -> list[SpanRecord]:
        """Return all recorded spans for a specific trace_id in chronological order."""
        with self._lock:
            return [s for s in self._spans if s.trace_id == trace_id]

    def list_traces(self, limit: int = 25) -> dict[str, list[SpanRecord]]:
        """Group recent spans by trace_id (newest trace first)."""
        with self._lock:
            grouped: OrderedDict[str, list[SpanRecord]] = OrderedDict()
            for span in reversed(self._spans):
                if span.trace_id not in grouped:
                    if len(grouped) >= limit:
                        continue
                    grouped[span.trace_id] = []
                grouped[span.trace_id].append(span)
            for spans in grouped.values():
                spans.reverse()
            return dict(grouped)

    def clear(self) -> None:
        """Clear buffered spans (intended for unit test isolation)."""
        with self._lock:
            self._spans.clear()


@lru_cache(maxsize=1)
def get_tracer() -> Tracer:
    """Return shared singleton Tracer."""
    return Tracer()
