"""
Observability API Router exposing Prometheus /metrics scrape endpoint,
JSON telemetry snapshots, and RBAC-protected distributed trace inspection.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.responses import PlainTextResponse

from app.exceptions.handlers import AppBaseException
from app.observability.metrics import MetricsRegistry, get_metrics_registry
from app.observability.tracing import Tracer, get_tracer
from app.schemas.observability import (
    MetricsSnapshotResponse,
    TraceDetailResponse,
    TraceListResponse,
)
from app.tools.base import Role

prometheus_router = APIRouter(tags=["Observability"])
router = APIRouter(prefix="/api/v1/observability", tags=["Observability"])

_TRACE_ALLOWED_ROLES: frozenset[Role] = frozenset({"ADMIN", "ENGINEER"})


def _check_trace_access(role: Role) -> None:
    if role not in _TRACE_ALLOWED_ROLES:
        raise AppBaseException(
            f"Role '{role}' is not authorized to inspect distributed traces.",
            status_code=status.HTTP_403_FORBIDDEN,
            details={"role": role},
        )


@prometheus_router.get(
    "/metrics",
    response_class=PlainTextResponse,
    summary="Prometheus Metrics Endpoint",
)
async def prometheus_metrics_endpoint(
    metrics: Annotated[MetricsRegistry, Depends(get_metrics_registry)],
) -> PlainTextResponse:
    """Expose live runtime metrics in Prometheus 0.0.4 text format."""
    return PlainTextResponse(
        content=metrics.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@router.get(
    "/metrics",
    response_model=MetricsSnapshotResponse,
    summary="JSON Telemetry Metrics Snapshot",
)
async def metrics_snapshot_endpoint(
    metrics: Annotated[MetricsRegistry, Depends(get_metrics_registry)],
) -> MetricsSnapshotResponse:
    """Return structured JSON counters and latency histograms."""
    snap = metrics.snapshot()
    return MetricsSnapshotResponse(
        counters=snap["counters"],
        histograms=snap["histograms"],
    )


@router.get(
    "/traces",
    response_model=TraceListResponse,
    summary="List Recent Distributed Traces",
)
async def list_traces_endpoint(
    tracer: Annotated[Tracer, Depends(get_tracer)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
) -> TraceListResponse:
    """List recent multi-span request traces (ADMIN and ENGINEER roles only)."""
    _check_trace_access(x_user_role)
    traces = tracer.list_traces(limit=limit)
    return TraceListResponse(count=len(traces), traces=traces)


@router.get(
    "/traces/{trace_id}",
    response_model=TraceDetailResponse,
    summary="Inspect Trace Spans By Trace ID",
)
async def get_trace_detail_endpoint(
    trace_id: str,
    tracer: Annotated[Tracer, Depends(get_tracer)],
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
) -> TraceDetailResponse:
    """Inspect all parent-child spans recorded for a specific trace_id."""
    _check_trace_access(x_user_role)
    spans = tracer.get_trace(trace_id)
    if not spans:
        raise AppBaseException(
            f"Trace '{trace_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"trace_id": trace_id},
        )
    return TraceDetailResponse(trace_id=trace_id, span_count=len(spans), spans=spans)
