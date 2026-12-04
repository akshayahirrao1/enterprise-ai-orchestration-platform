"""
Pydantic schemas for Phase 11 Observability & Telemetry API endpoints.
"""

from typing import Any

from pydantic import BaseModel, Field

from app.observability.tracing import SpanRecord


class MetricsSnapshotResponse(BaseModel):
    counters: dict[str, Any] = Field(default_factory=dict)
    histograms: dict[str, Any] = Field(default_factory=dict)


class TraceListResponse(BaseModel):
    count: int
    traces: dict[str, list[SpanRecord]] = Field(default_factory=dict)


class TraceDetailResponse(BaseModel):
    trace_id: str
    span_count: int
    spans: list[SpanRecord] = Field(default_factory=list)
