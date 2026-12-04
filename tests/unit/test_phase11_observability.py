"""
Unit and API tests for Phase 11 Observability & Telemetry:
structured JSON logging with PII redaction, Prometheus metrics exposition,
parent-child distributed span tracing with W3C traceparent, and RBAC trace APIs.
"""

import json
import logging

import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.main import create_app
from app.observability import (
    JsonLogFormatter,
    MetricsRegistry,
    Tracer,
    bind_context,
    get_metrics_registry,
    get_tracer,
    parse_traceparent,
    reset_context,
)


def test_structured_json_logging_context_and_pii_redaction():
    """Verify JsonLogFormatter attaches contextvars IDs and masks sensitive tokens."""
    formatter = JsonLogFormatter()
    fake_secret = "sk-" + "logsecret1234567890"
    tokens = bind_context(
        request_id="req-log-1",
        trace_id="a" * 32,
        span_id="b" * 16,
        user_id="alice",
        role="ENGINEER",
        tenant_id="acme",
    )
    try:
        record = logging.LogRecord(
            name="test.obs",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="User alice@acme.com sent token %s",
            args=(fake_secret,),
            exc_info=None,
        )
        rendered = formatter.format(record)
        parsed = json.loads(rendered)
        assert parsed["request_id"] == "req-log-1"
        assert parsed["trace_id"] == "a" * 32
        assert parsed["span_id"] == "b" * 16
        assert parsed["user_id"] == "alice"
        assert parsed["role"] == "ENGINEER"
        assert parsed["tenant_id"] == "acme"
        assert "[REDACTED_EMAIL]" in parsed["message"]
        assert "[REDACTED_SECRET]" in parsed["message"]
        assert fake_secret not in parsed["message"]
    finally:
        reset_context(tokens)


def test_metrics_registry_prometheus_exposition_and_snapshot():
    """Verify counters, histograms, JSON snapshot, and Prometheus 0.0.4 rendering."""
    reg = MetricsRegistry()
    reg.inc(
        "http_requests_total", labels={"method": "GET", "path": "/health", "status_code": "200"}
    )
    reg.inc(
        "http_requests_total", labels={"method": "GET", "path": "/health", "status_code": "200"}
    )
    reg.observe("llm_latency_ms", 12.5, labels={"provider": "mock", "model": "test"})
    reg.observe("llm_latency_ms", 37.5, labels={"provider": "mock", "model": "test"})

    snap = reg.snapshot()
    assert snap["counters"]["http_requests_total"][0]["value"] == 2.0
    assert snap["histograms"]["llm_latency_ms"][0]["count"] == 2
    assert snap["histograms"]["llm_latency_ms"][0]["avg"] == 25.0

    prom = reg.render_prometheus()
    assert "# TYPE http_requests_total counter" in prom
    assert 'http_requests_total{method="GET",path="/health",status_code="200"} 2.0' in prom
    assert "# TYPE llm_latency_ms histogram" in prom
    assert 'llm_latency_ms_bucket{le="25.0",model="test",provider="mock"} 1' in prom
    assert 'llm_latency_ms_bucket{le="+Inf",model="test",provider="mock"} 2' in prom
    assert 'llm_latency_ms_sum{model="test",provider="mock"} 50.0' in prom


def test_tracer_parent_child_links_and_w3c_traceparent_parsing():
    """Verify nested spans share trace_id, link parent_span_id, and parse traceparent."""
    tid, pid = parse_traceparent("00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01")
    assert tid == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert pid == "00f067aa0ba902b7"
    assert parse_traceparent("invalid-header") == (None, None)

    tracer = Tracer()
    with tracer.start_span("root", kind="server", trace_id=tid, parent_span_id=pid):
        with tracer.start_span("child.llm", kind="client"):
            pass

    spans = tracer.get_trace(tid)
    assert len(spans) == 2
    child, root = spans[0], spans[1]
    assert root.name == "root"
    assert root.parent_span_id == pid
    assert child.name == "child.llm"
    assert child.parent_span_id == root.span_id


@pytest.mark.asyncio
async def test_observability_end_to_end_http_llm_tool_metrics_and_traces(test_settings: Settings):
    """Verify /metrics, /api/v1/observability/metrics, traces RBAC, and child spans."""
    get_metrics_registry().reset()
    get_tracer().clear()

    gateway = LLMGateway(
        providers={"mock": MockLLMClient(default_model="test-model", simulate_latency_ms=1.0)},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    app = create_app(settings=test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_llm_gateway] = lambda: gateway

    incoming_trace = "00-11112222333344445555666677778888-9999aaaabbbbcccc-01"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Execute Chat + Tool with W3C traceparent propagation
        chat_resp = await client.post(
            "/api/v1/chat",
            headers={"traceparent": incoming_trace, "X-Request-ID": "obs-req-1"},
            json={"prompt": "Summarize observability in one line."},
        )
        assert chat_resp.status_code == 200
        assert chat_resp.headers["X-Trace-ID"] == "11112222333344445555666677778888"
        assert chat_resp.headers["X-Request-ID"] == "obs-req-1"
        assert "traceparent" in chat_resp.headers

        tool_resp = await client.post(
            "/api/v1/tools/calculator/execute",
            headers={"X-User-Role": "USER"},
            json={"arguments": {"expression": "10 + 5"}},
        )
        assert tool_resp.status_code == 200

        # 2. Scrape Prometheus /metrics (no auth needed)
        prom_resp = await client.get("/metrics")
        assert prom_resp.status_code == 200
        assert "text/plain" in prom_resp.headers["content-type"]
        assert "http_requests_total" in prom_resp.text
        assert "llm_requests_total" in prom_resp.text
        assert "llm_tokens_total" in prom_resp.text
        assert "tool_executions_total" in prom_resp.text

        # 3. Inspect JSON metrics snapshot
        snap_resp = await client.get("/api/v1/observability/metrics")
        assert snap_resp.status_code == 200
        counters = snap_resp.json()["counters"]
        assert "llm_requests_total" in counters
        assert "tool_executions_total" in counters

        # 4. Trace endpoints enforce RBAC (USER -> 403, ENGINEER -> 200)
        denied = await client.get(
            "/api/v1/observability/traces",
            headers={"X-User-Role": "USER"},
        )
        assert denied.status_code == 403

        list_traces = await client.get(
            "/api/v1/observability/traces",
            headers={"X-User-Role": "ENGINEER"},
        )
        assert list_traces.status_code == 200
        assert list_traces.json()["count"] >= 2

        trace_detail = await client.get(
            "/api/v1/observability/traces/11112222333344445555666677778888",
            headers={"X-User-Role": "ADMIN"},
        )
        assert trace_detail.status_code == 200
        span_names = [s["name"] for s in trace_detail.json()["spans"]]
        assert "llm.generate" in span_names
        assert "HTTP POST /api/v1/chat" in span_names

        missing_trace = await client.get(
            "/api/v1/observability/traces/doesnotexist",
            headers={"X-User-Role": "ADMIN"},
        )
        assert missing_trace.status_code == 404
