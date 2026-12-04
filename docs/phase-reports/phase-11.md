# Phase 11 — Observability & Telemetry (Structured Logging, Metrics & Distributed Tracing)

## Objective
The objective of Phase 11 is to introduce full-stack **Observability & Telemetry** (`app/observability/`) across HTTP requests, LLM calls, tool executions, RAG retrieval, and LangGraph workflows using structured JSON logs, Prometheus-compatible metrics, and W3C `traceparent`-compatible parent-child distributed tracing.

---

## What We Built
1. **Async-Safe Correlation & Trace Context (`app/observability/context.py`)**:
   - `contextvars`-backed propagation of `request_id`, `trace_id`, `span_id`, `user_id`, `role`, and `tenant_id` via `bind_context()`, `reset_context()`, and `get_context()`, plus W3C `parse_traceparent()` parsing.
2. **PII-Redacted Structured JSON Logging (`app/observability/logging.py`)**:
   - `JsonLogFormatter` emits single-line JSON log entries enriched with active correlation/trace IDs and automatically scrubs secrets/PII via `detect_and_redact()`. Controlled cleanly via `Settings.enable_json_logging`.
3. **Thread-Safe Metrics Registry & Prometheus Exporter (`app/observability/metrics.py`)**:
   - Tracks `http_requests_total`, `http_request_duration_ms`, `llm_requests_total`, `llm_tokens_total`, `llm_estimated_cost_usd_total`, `llm_fallback_total`, `llm_latency_ms`, `tool_executions_total`, and `rag_retrievals_total`.
   - Exports both `render_prometheus()` (Prometheus `0.0.4` text format with `# HELP`, `# TYPE`, and latency histogram buckets) and `snapshot()` (structured JSON).
4. **In-Process Distributed Span Tracer (`app/observability/tracing.py`)**:
   - `Tracer.start_span()` links parent and child spans (`HTTP ... -> rag.query / workflow.run / multi_agent.run -> llm.generate / tool.execute`), recording wall-clock `duration_ms`, status (`ok` / `error`), and span attributes in a bounded ring buffer.
5. **End-to-End Platform Instrumentation**:
   - **`app/main.py`**: `RequestCorrelationMiddleware` parses incoming `traceparent`/`X-Trace-ID`, creates root HTTP server spans, records HTTP counters/latencies, and attaches `X-Request-ID`, `X-Trace-ID`, and `traceparent` headers on every response.
   - **`app/llm/gateway.py`**: `llm.generate` spans + provider/model token, cost, latency, and fallback counters.
   - **`app/tools/registry.py`**: `tool.execute` spans + per-tool/per-role success/denied/timeout/error counters.
   - **`app/services/rag.py`**, **`app/workflows/engine.py`**, **`app/workflows/multi_agent.py`**: Parent orchestration spans (`rag.query`, `workflow.run`, `multi_agent.run`) and `rag_retrievals_total`.
6. **Observability Endpoints (`app/routers/observability.py`, `app/schemas/observability.py`)**:
   - `GET /metrics`: Prometheus `text/plain; version=0.0.4` scrape endpoint (exempt from API-key middleware for Prometheus collectors).
   - `GET /api/v1/observability/metrics`: Structured JSON telemetry snapshot.
   - `GET /api/v1/observability/traces` & `GET /api/v1/observability/traces/{trace_id}`: RBAC-protected trace inspection (`ADMIN` and `ENGINEER` only; HTTP `403` for other roles, `404` if missing).
7. **Phase 11 Tests (`tests/unit/test_phase11_observability.py`)**:
   - 4 comprehensive unit & API tests verifying JSON logs + PII redaction, Prometheus formatting, W3C `traceparent` child-span linking, live Chat/Tool metric recording, and RBAC trace endpoints.

---

## Why We Built It
Without telemetry, production AI failures look opaque: you cannot tell whether latency spiked inside Qdrant, a specific LLM provider timed out before fallback, which customer/role burned unexpected token spend, or why a multi-agent workflow retried. Unified `request_id` + `trace_id` correlation ties HTTP logs, LLM token/cost telemetry, tool outcomes, and agent spans into one searchable trace.

---

## Architecture

```text
Incoming Request (optional traceparent / X-Trace-ID / X-Request-ID)
  │
  ▼
[ RequestCorrelationMiddleware ] ──► bind contextvars + root span ("HTTP METHOD /path")
  │
  ├──► [ LLMGateway.generate ]   ──► child span ("llm.generate") + tokens/cost/latency metrics
  ├──► [ ToolRegistry.execute ]  ──► child span ("tool.execute") + tool_executions_total
  ├──► [ RAGService.query ]      ──► child span ("rag.query") + rag_retrievals_total
  └──► [ LangGraph / Agents ]    ──► spans ("workflow.run" / "multi_agent.run")
  │
  ▼
Response Headers (X-Request-ID, X-Trace-ID, traceparent) + /metrics & /api/v1/observability/*
```

---

## Data Flow
1. Incoming requests enter `RequestCorrelationMiddleware`, which extracts or creates `request_id` and `trace_id`, binds them in `contextvars`, and opens the root server span.
2. Downstream calls (`RAGService`, `WorkflowEngine`, `MultiAgentOrchestrator`, `LLMGateway`, `ToolRegistry`) automatically inherit `trace_id` and `parent_span_id` from `contextvars` to emit linked child spans.
3. Counters and latency histograms increment in thread-safe memory inside `MetricsRegistry`.
4. `finally` records `http_requests_total` and `http_request_duration_ms`, resets `contextvars`, and exposes live data on `/metrics`, `/api/v1/observability/metrics`, and `/api/v1/observability/traces`.

---

## Files Created
- `app/observability/__init__.py` — Exports context, logging, metrics, and tracing helpers.
- `app/observability/context.py` — `contextvars` binding and W3C `parse_traceparent()`.
- `app/observability/logging.py` — `JsonLogFormatter` and `configure_logging()`.
- `app/observability/metrics.py` — Thread-safe `MetricsRegistry` with Prometheus `0.0.4` exporter.
- `app/observability/tracing.py` — `SpanRecord`, `SpanHandle`, and `Tracer`.
- `app/schemas/observability.py` — `MetricsSnapshotResponse`, `TraceListResponse`, `TraceDetailResponse`.
- `app/routers/observability.py` — `/metrics`, `/api/v1/observability/metrics`, and `/api/v1/observability/traces*`.
- `tests/unit/test_phase11_observability.py` — 4 unit and API telemetry tests.
- `docs/phase-reports/phase-11.md` — This phase report.

---

## Files Modified
- `app/config/settings.py` — Cleaned security section and added `enable_json_logging` and `enable_metrics`.
- `app/llm/gateway.py` — Instrumented `LLMGateway.generate()` with `llm.generate` spans and token/cost/latency/fallback metrics.
- `app/tools/registry.py` — Instrumented `ToolRegistry.execute()` with `tool.execute` spans and status counters.
- `app/services/rag.py` — Instrumented `RAGService.query()` with `rag.query` spans and `rag_retrievals_total`.
- `app/workflows/engine.py` & `app/workflows/multi_agent.py` — Instrumented `run()` with `workflow.run` / `multi_agent.run` spans.
- `app/schemas/__init__.py` & `app/routers/__init__.py` — Re-exported observability schemas and routers.
- `app/main.py` — Added full trace/metrics HTTP middleware, structured logging config, and mounted `/metrics` + `/api/v1/observability/*`.

---

## Important Classes
- `MetricsRegistry` (`app/observability/metrics.py`): Thread-safe counter & latency histogram collector with Prometheus and JSON exporters.
- `Tracer` (`app/observability/tracing.py`): Bounded distributed span recorder supporting nested context managers and trace lookup.
- `JsonLogFormatter` (`app/observability/logging.py`): Structured JSON formatter automatically enriched with `contextvars` and PII redaction.

---

## Important Functions
- `bind_context()` / `reset_context()` (`app/observability/context.py`): Manages async-safe request and trace propagation.
- `parse_traceparent()` (`app/observability/context.py`): Extracts W3C `trace_id` and `parent_span_id`.
- `MetricsRegistry.render_prometheus()` (`app/observability/metrics.py`): Formats Prometheus `0.0.4` scrape output.

---

## Error Handling
- **Span Exception Tracking**: `Tracer.start_span()` captures exceptions inside `try ... except`, marks `status="error"` with `error=str(exc)` in `finally`, resets `contextvars`, and re-raises without swallowing application errors.
- **Middleware Resilience**: `RequestCorrelationMiddleware` uses `try ... finally` so `http_requests_total` and `reset_context()` still run even if downstream calls raise.
- **Trace Authorization & Lookup**: Non-privileged roles (`USER`, `READ_ONLY`) requesting `/api/v1/observability/traces*` receive HTTP `403`; unknown trace IDs return HTTP `404`.

---

## Tests
- **Ruff Lint & Format**: `All checks passed!`, `100 files already formatted`.
- **Unit & Integration Tests (`.\.venv\Scripts\python.exe -m pytest tests/unit -v`)**: **90 passed in 5.59s** (all 4 new tests in `tests/unit/test_phase11_observability.py` plus all 86 existing Phase 0–10 tests pass).

---

## Commands
```bash
# Lint, format check, and unit test suite
.\.venv\Scripts\python.exe -m ruff check app evaluation tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app evaluation tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v
```

---

## Deployment & CI/CD
- Pure-Python standard-library telemetry guarantees zero extra CI/Docker package failures while speaking standard Prometheus `0.0.4` and W3C `traceparent` protocols directly.

---

## Failure Scenarios
1. **Unlinked Async Spans Under Concurrent Traffic**:
   - Solved via `contextvars` (`bind_context` / `reset_context` tokens), keeping concurrent requests completely isolated.
2. **Trace/Log Leaks From Sensitive Prompts**:
   - `JsonLogFormatter` runs `detect_and_redact()` automatically so leaked credentials/emails never reach log aggregators.

---

## Trade-offs
1. **Zero-Dependency In-Process Exporter vs Dedicated OTLP / `prometheus_client` SDK Coupling**:
   - *Trade-off*: In-memory traces and counters reset when a worker restarts.
   - *Gain*: Standard `/metrics` Prometheus scraping and W3C `traceparent` tracing work out of the box everywhere, and OTLP collectors can be plugged directly into `Tracer` later without changing caller code.

---

## What I Learned
- How `contextvars` propagate `request_id`, `trace_id`, and `span_id` across FastAPI `async`/`await` call trees without passing context arguments to every helper.
- Why Prometheus `0.0.4` requires sorted label tuples and cumulative latency buckets (`le="..."`, `le="+Inf"`).
- Why separating `/metrics` (unauthenticated scraper route) from `/api/v1/observability/traces` (RBAC-protected diagnostic endpoint) balances monitoring ergonomics with security.

---

## 60-Second Interview Explanation
> *"In Phase 11, I added unified observability across our entire AI platform—covering structured JSON logging, Prometheus metrics, and distributed tracing. Every HTTP request enters a correlation middleware that parses W3C `traceparent` headers or generates a `trace_id` and binds `request_id`, `trace_id`, `user_id`, and `role` via `contextvars`. Inside `JsonLogFormatter`, logs automatically include those IDs and pass through PII redaction. Meanwhile, `RequestCorrelationMiddleware`, `LLMGateway`, `ToolRegistry`, `RAGService`, and our LangGraph engines all emit parent-child spans into `Tracer` alongside counters and latency histograms for requests, tokens, estimated USD cost, fallbacks, tool outcomes, and RAG hits—exposed via a standard Prometheus `/metrics` endpoint and RBAC-protected `/api/v1/observability/traces` APIs."*

---

## Interview Questions
1. **Q: How do nested `llm.generate` and `tool.execute` spans know their parent span without passing `span_id` through every function signature?**
   - *A*: `Tracer.start_span()` reads the current `span_id` from a `contextvars.ContextVar`, attaches it as `parent_span_id`, binds the new child `span_id` with a `Token`, and restores the previous `Token` in `finally`.
2. **Q: Why keep `GET /metrics` outside `/api/v1/*` API-key middleware while protecting `/api/v1/observability/traces`?**
   - *A*: Prometheus scrapers pull aggregate numeric metrics from `/metrics` on internal networks, whereas `/traces` contains request-specific attributes and paths restricted to `ADMIN` and `ENGINEER`.
3. **Q: Why generate W3C `traceparent` headers (`00-<trace_id>-<span_id>-01`)?**
   - *A*: It matches the OpenTelemetry/W3C standard, allowing upstream API gateways and downstream microservices to link traces across process boundaries cleanly.
4. **Q: How do you prevent observability logs from leaking customer PII?**
   - *A*: `JsonLogFormatter` routes rendered log messages through `detect_and_redact()` before outputting JSON lines.
