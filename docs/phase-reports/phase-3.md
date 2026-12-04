# Phase 3 — LLM Gateway

## Objective
The objective of Phase 3 is to upgrade the minimal Phase 1 LLM abstraction into a production-grade, provider-agnostic **LLM Gateway**. The gateway isolates the rest of the application from provider outages, transient timeouts, rate limits, and vendor lock-in while adding model metadata, token/cost estimation, Tenacity-backed exponential retries, automatic fallback routing, and end-to-end `X-Request-ID` propagation.

---

## What We Built
1. **Model Metadata Catalog & Cost Estimation (`app/llm/models.py`)**:
   - `ModelMetadata` immutable dataclass describing `model_id`, `provider`, `tier`, `context_window`, token pricing, tool support, and `is_local`.
   - `DEFAULT_MODEL_CATALOG` covering local Ollama models (`llama3.2:1b`, `llama3.2:3b`, `mistral:latest`, `qwen2.5:7b`), mock models, and optional cloud models (`gpt-4o-mini`, `gpt-4o`).
   - `estimate_cost_usd()` returning `0.0` for local models and precise USD estimates for priced cloud models.
2. **Multi-Provider Adapters**:
   - `app/llm/openai_client.py`: Async `OpenAIClient` supporting OpenAI and OpenAI-compatible chat completion APIs (`/chat/completions`), Bearer auth checks, token/cost extraction, and `X-Request-ID` header propagation.
   - `app/llm/ollama.py`: Enhanced `OllamaClient` with `X-Request-ID` propagation and structured error classification.
   - `app/llm/mock.py`: Enhanced `MockLLMClient` supporting `fail_first_n_calls` for deterministic retry testing, `request_id` recording, and cost calculation.
   - `app/llm/base.py`: Extended `LLMResult` (`estimated_cost_usd`, `fallback_used`, `attempts`, `request_id`) and extracted shared `raise_mapped_httpx_error()` helper to avoid duplicated HTTP error handling across adapters.
3. **Central `LLMGateway` (`app/llm/gateway.py`)**:
   - Multi-provider registry (`ollama`, `openai`, `mock`).
   - Exponential backoff retries via `tenacity` (`AsyncRetrying`, `stop_after_attempt`, `wait_exponential`) applied only to transient errors (`LLMTimeoutError` and `LLMProviderError(retryable=True)`).
   - Automatic fallback routing to a secondary provider/model if the primary exhausts retries.
   - `health_check_all()` reporting individual provider health on `/health/ready`.
4. **Structured Exceptions & Telemetry Schemas**:
   - `app/exceptions/handlers.py`: Added `AllProvidersFailedError` (HTTP 503) and structured `metadata` payloads (`provider`, `model`, `retryable`, `attempts`) on `AppBaseException` responses.
   - `app/schemas/chat.py`: Added optional `provider` override on `ChatRequest`, `estimated_cost_usd` on `UsageMetadata`, and `fallback_used` / `attempts` on `ChatResponse`.
5. **Service & Router Integration**:
   - `app/llm/__init__.py`: Added `get_llm_gateway()` factory wiring registered adapters from `Settings`.
   - `app/services/chat.py`, `app/routers/chat.py`, `app/routers/health.py`: Routed requests through `LLMGateway`, unified correlation ID propagation between `RequestCorrelationMiddleware` and `ChatResponse`, and exposed per-provider readiness.
6. **Phase 3 Unit Tests (`tests/unit/test_phase3_gateway.py`)**:
   - 9 new tests verifying catalog pricing, Tenacity retry recovery, non-retryable error short-circuiting, fallback failover, 503 dual-failure handling, OpenAI adapter parsing, and end-to-end API correlation/fallback metadata.

---

## Why We Built It
In real enterprise deployments, single-provider calls fail constantly: local Ollama instances restart during model reloads, cloud APIs return HTTP 429 rate limits or 502s, and transient network timeouts occur. Without a centralized gateway:
- Every agent and service would duplicate retry loops, timeouts, and error-mapping logic.
- A single provider outage would bring down the entire platform.
- Token costs and request traces would be invisible across providers.

The LLM Gateway centralizes resilience, telemetry, and multi-provider portability in one tested boundary.

---

## Architecture

```text
ChatService / Future Agents
            │
            ▼
┌──────────────────────────────────────────────────────────┐
│ LLMGateway (app/llm/gateway.py)                          │
│ ├─ Correlation ID Propagation (X-Request-ID)             │
│ ├─ Tenacity Exponential Backoff (retryable errors only)  │
│ ├─ Automatic Fallback Routing (Primary -> Fallback)      │
│ └─ Model Catalog & Cost Telemetry (app/llm/models.py)    │
└───────────────────────────┬──────────────────────────────┘
                            │
       ┌────────────────────┼────────────────────┐
       ▼                    ▼                    ▼
  OllamaClient         OpenAIClient        MockLLMClient
  (Local GPU/CPU)   (Optional Cloud API)  (Offline / CI)
```

---

## Data Flow
1. `ChatRequest` arrives at `/api/v1/chat` with optional `model` and `provider` overrides.
2. `RequestCorrelationMiddleware` attaches `request_id`; `chat_endpoint` passes the exact same `request_id` to `ChatService`.
3. `ChatService` calls `LLMGateway.generate(..., request_id=request_id)`.
4. `LLMGateway` resolves the target adapter and executes `_invoke_with_retries` under Tenacity backoff.
5. Transient errors (`LLMTimeoutError`, retryable `LLMProviderError`) trigger bounded retries; non-retryable errors (`InvalidModelError`, missing API key) fail immediately without wasting retries.
6. If the primary provider exhausts retries and a fallback is configured, `LLMGateway` invokes the fallback provider/model and returns `fallback_used=True` with total `attempts`.
7. If both primary and fallback fail, `LLMGateway` raises `AllProvidersFailedError` (HTTP 503 with attempt history).

---

## Files Created
- `app/llm/models.py` — Model metadata catalog and USD cost estimation utilities.
- `app/llm/openai_client.py` — Optional OpenAI-compatible async HTTP adapter.
- `app/llm/gateway.py` — Core `LLMGateway` with Tenacity retries, fallback routing, and health checks.
- `tests/unit/test_phase3_gateway.py` — 9 unit tests for Phase 3 gateway features.
- `docs/phase-reports/phase-3.md` — This phase report.

---

## Files Modified
- `app/config/settings.py` — Added `fallback_provider`, `openai_api_key`, `openai_base_url`, `llm_retry_backoff_factor`, `llm_retry_base_wait_seconds`.
- `app/exceptions/handlers.py` — Added `AllProvidersFailedError` (503) and structured `details`/`metadata` on domain exceptions.
- `app/exceptions/__init__.py` — Exported `AllProvidersFailedError`.
- `app/schemas/chat.py` — Added `provider`, `estimated_cost_usd`, `fallback_used`, and `attempts` fields.
- `app/llm/base.py` — Extended `LLMResult`, added `request_id` to `BaseLLMClient.generate()`, and added shared `raise_mapped_httpx_error()`.
- `app/llm/mock.py` — Added `fail_first_n_calls`, call tracking, `request_id`, and cost calculation.
- `app/llm/ollama.py` — Added `X-Request-ID` header propagation and shared HTTP error mapping.
- `app/llm/__init__.py` — Added `get_llm_gateway()` dependency factory.
- `app/services/chat.py` — Wired `LLMGateway` invocation and telemetry mapping.
- `app/routers/chat.py` — Wired `get_llm_gateway`, propagated middleware `request_id` consistently.
- `app/routers/health.py` — Updated `/health/ready` to report per-provider health from `LLMGateway`.
- `tests/conftest.py` — Configured `LLM_RETRY_BASE_WAIT_SECONDS=0.0` for instant unit tests.

---

## Important Classes
- `LLMGateway` (`app/llm/gateway.py`): Orchestrates provider selection, Tenacity retry loops, fallback execution, and provider health checks.
- `ModelMetadata` (`app/llm/models.py`): Immutable catalog entry holding context windows, tiers, and pricing.
- `OpenAIClient` (`app/llm/openai_client.py`): Provider adapter for OpenAI / OpenAI-compatible APIs over `httpx`.
- `AllProvidersFailedError` (`app/exceptions/handlers.py`): Terminal 503 error recording attempt diagnostics across primary and fallback providers.

---

## Important Functions
- `LLMGateway.generate()` (`app/llm/gateway.py`): Executes primary inference with retries and fails over to secondary provider/model if needed.
- `raise_mapped_httpx_error()` (`app/llm/base.py`): Shared helper converting `httpx` timeouts, connection drops, and HTTP 4xx/5xx codes into structured domain exceptions.
- `estimate_cost_usd()` (`app/llm/models.py`): Computes estimated USD cost from model catalog rates.
- `get_llm_gateway()` (`app/llm/__init__.py`): FastAPI dependency factory building the gateway with registered providers.

---

## Error Handling
- **Transient Network/Timeout/429/5xx Errors**: Marked `retryable=True` and retried via Tenacity exponential backoff.
- **Client/Config Errors (HTTP 404 Unknown Model, Missing `OPENAI_API_KEY`)**: Marked non-retryable or `InvalidModelError` (HTTP 400), failing immediately without useless retries.
- **Primary Exhausted + Fallback Configured**: Logs warning and transparently fails over to secondary provider/model (`fallback_used=True`).
- **Primary + Fallback Both Fail**: Raises `AllProvidersFailedError` (HTTP 503) carrying structured attempt summaries and the correlation `request_id`.

---

## Tests
- **Ruff Lint**: `.\.venv\Scripts\python.exe -m ruff check app tests` -> `All checks passed!`
- **Ruff Format**: `.\.venv\Scripts\python.exe -m ruff format --check app tests` -> `30 files already formatted`
- **Pytest + Coverage**: `.\.venv\Scripts\python.exe -m pytest tests/unit -v --cov=app --cov-report=term-missing`
  - **Result**: **44 passed in 5.33s**, **88% total statement coverage** across `app/` (`99%` on `app/llm/gateway.py`, `100%` on `app/llm/models.py` and `app/llm/mock.py`).

---

## Commands
```bash
# Run linter & formatting checks
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m ruff format --check app tests

# Run full unit test suite with coverage
.\.venv\Scripts\python.exe -m pytest tests/unit -v --cov=app --cov-report=term-missing
```

---

## Deployment
- All new settings (`FALLBACK_PROVIDER`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_RETRY_BACKOFF_FACTOR`, `LLM_RETRY_BASE_WAIT_SECONDS`) are 12-Factor environment variables with safe local defaults.
- Existing Docker builds require no Dockerfile changes since `tenacity` is already declared in `pyproject.toml`.

---

## CI/CD
- Every push to `main` automatically runs Ruff, Mypy, all 44 unit tests with coverage, and the Docker container smoke check.

---

## Failure Scenarios
1. **Temporary Ollama Timeout / Spike**:
   - Retried up to `LLM_MAX_RETRIES` times with exponential backoff; recovers cleanly if subsequent attempt succeeds.
2. **Primary Provider Complete Outage with Fallback Enabled**:
   - After primary retries exhaust, `LLMGateway` automatically routes to `FALLBACK_PROVIDER` + `FALLBACK_MODEL` and sets `fallback_used=True` in `ChatResponse`.
3. **Both Primary and Fallback Offline**:
   - Returns HTTP 503 `AllProvidersFailedError` with diagnostic attempt metadata and correlation ID.
4. **Invalid Model Name (HTTP 404 from Provider)**:
   - Mapped to `InvalidModelError` (HTTP 400) and **not** retried.

---

## Trade-offs
1. **Lightweight `httpx` OpenAI Adapter vs Official `openai` SDK**:
   - *Trade-off*: We hand-craft the JSON payload for `/chat/completions`.
   - *Gain*: Zero heavy vendor SDK dependency, works out-of-the-box with any OpenAI-compatible server (OpenAI, vLLM, LiteLLM, Groq), and keeps full control over timeouts and `X-Request-ID` headers.
2. **In-Code Model Catalog (`DEFAULT_MODEL_CATALOG`) vs Database Table**:
   - *Trade-off*: Pricing/context changes require a code update until Phase 14 (PostgreSQL).
   - *Gain*: Zero database latency or startup coupling while establishing typed metadata for Phase 4 (Model Router).

---

## What I Learned
- Why retries must be selective: retrying a 400/404 `InvalidModelError` or missing API key wastes latency, while retrying 429/502/timeouts improves availability.
- How shared error-mapping helpers keep multiple provider adapters concise and consistent.
- Why correlation IDs must match identically across HTTP response headers, middleware state, JSON response bodies, and outbound provider calls.

---

## 60-Second Interview Explanation
> *"In Phase 3, I evolved our LLM layer into a resilient, provider-agnostic LLM Gateway. Rather than letting services talk directly to a single model client, `LLMGateway` manages a registry of standardized adapters—local Ollama, an OpenAI-compatible HTTP adapter, and a deterministic Mock adapter for CI. It handles selective Tenacity exponential-backoff retries only for transient errors like timeouts or 5xx/429 responses while failing fast on 400/404 configuration errors. If a primary provider exhausts its retries, the gateway automatically fails over to a configured fallback provider and model, propagating the `X-Request-ID` across every hop and returning token counts, estimated USD cost from a model catalog, attempt counts, and fallback flags."*

---

## Interview Questions
1. **Q: Why shouldn't an LLM Gateway retry every exception?**
   - *A*: Non-transient errors like `InvalidModelError` (404), bad request schema (400), or missing API keys will fail identically on every retry, wasting time and blocking worker threads. Only transient errors (timeouts, network drops, 429 rate limits, 5xx errors) should be retried.
2. **Q: How does exponential backoff help during an LLM outage or rate limit?**
   - *A*: Waiting progressively longer (`base * factor^attempt`) avoids hammering an already overloaded inference server (preventing thundering-herd failures) while giving transient spikes time to recover.
3. **Q: What happens when both the primary and fallback providers fail?**
   - *A*: `LLMGateway` raises `AllProvidersFailedError` (HTTP 503 Service Unavailable) containing structured `attempts` diagnostics and the `X-Request-ID` so callers and operators know every step that failed.
4. **Q: Why build `OpenAIClient` with `httpx` instead of importing the `openai` package?**
   - *A*: Keeps dependencies minimal, gives identical timeout/header/connection pooling semantics as `OllamaClient`, and works uniformly with any OpenAI-compatible inference engine (vLLM, Groq, Together, LiteLLM).
5. **Q: How do you track whether a response came from a fallback?**
   - *A*: `LLMResult` and `ChatResponse` explicitly expose `fallback_used: bool` and `attempts: int`, allowing observability dashboards to alert if fallback rates spike.
6. **Q: Why propagate `X-Request-ID` all the way to downstream LLM providers?**
   - *A*: Enables end-to-end distributed tracing from the user's browser through FastAPI, `LLMGateway`, and downstream inference server logs.
7. **Q: How does `MockLLMClient.fail_first_n_calls` improve testing?**
   - *A*: It lets unit tests deterministically simulate a flaky provider that fails twice and succeeds on attempt #3, proving Tenacity retry logic works without sleeping or mocking internal Tenacity internals.
8. **Q: Why separate the Model Catalog (`models.py`) from the Gateway (`gateway.py`)?**
   - *A*: The catalog stores static capabilities (context windows, tiers, pricing), decoupling metadata lookup from runtime execution—and directly preparing the foundation for Phase 4's intelligent Model Router.
9. **Q: How does `/health/ready` behave in Phase 3?**
   - *A*: It calls `LLMGateway.health_check_all()` and reports per-provider readiness (`provider:ollama`, `provider:mock`, etc.) alongside overall `llm_gateway` status.
10. **Q: How is Phase 3 prepared for Phase 4 (Model Router)?**
    - *A*: `LLMGateway.generate()` already accepts dynamic `provider` and `model` parameters, and `models.py` already classifies models into `fast`, `standard`, and `strong` tiers with context limits and cost metadata.

---

## Understanding Checklist
- [x] I understand why `LLMGateway` wraps multiple `BaseLLMClient` adapters.
- [x] I understand the difference between retryable transient failures and non-retryable client/config errors.
- [x] I understand how exponential backoff retries and fallback routing work together.
- [x] I understand how token usage and USD cost estimation work across local vs cloud models.
- [x] I understand how `X-Request-ID` is propagated consistently from ingress to LLM adapters.

---

## Known Limitations
- Model selection is still static/explicit (`DEFAULT_MODEL` or caller override); automatic signal-based model routing arrives in Phase 4.
- Circuit breaking (short-circuiting calls to a known-dead provider without waiting for timeouts) is deferred to Phase 23 (Reliability & Recovery).

---

## Next Phase
**Phase 4 — Model Router**:
- Build intelligent dynamic model selection using signals (task type, complexity, latency SLA, context size, availability, cost, and required capability).
- Benchmark single-model strategy vs model-routing strategy on latency, task success, token usage, and cost.
