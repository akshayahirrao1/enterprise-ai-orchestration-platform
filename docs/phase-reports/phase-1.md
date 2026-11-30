# Phase 1 — Minimal FastAPI AI Service

## Objective
The objective of Phase 1 is to build the initial end-to-end vertical slice of the Enterprise AI Orchestration Platform: `Client -> FastAPI Ingress -> Chat Service -> Provider-Agnostic LLM Gateway -> Local/Mock Model -> Response`. This establishes a production-grade, type-safe API foundation with structured input/output validation, correlation tracking, domain error boundaries, and deterministic offline testability before adding complex agent graphs or vector databases.

---

## What We Built
1. **Type-Safe Configuration**:
   - `app/config/settings.py`: Built using `pydantic-settings.BaseSettings`, supporting environment variables, `.env` file ingestion, environment-aware defaults, and cached singleton instantiation via `@lru_cache`.
2. **Pydantic Schemas**:
   - `app/schemas/health.py`: `HealthResponse` (liveness probe) and `ReadinessResponse` (dependency probe).
   - `app/schemas/chat.py`: `ChatRequest` (with input length and temperature validations), `ChatResponse`, and `UsageMetadata` (token metrics and execution duration).
3. **Structured Domain Exceptions & Error Boundaries**:
   - `app/exceptions/handlers.py`: `AppBaseException`, `LLMProviderError` (502 Bad Gateway), `LLMTimeoutError` (504 Gateway Timeout), and `InvalidModelError` (400 Bad Request). Registered global exception handlers transforming all uncaught exceptions into clean JSON error envelopes containing correlation request IDs.
4. **Provider-Agnostic LLM Gateway**:
   - `app/llm/base.py`: `BaseLLMClient` abstract interface and `LLMResult` dataclass.
   - `app/llm/mock.py`: Deterministic `MockLLMClient` for offline testing, CI automation, and latency/error simulation.
   - `app/llm/ollama.py`: `OllamaClient` connecting to local Ollama inference server (`/api/generate`) with native timeout handling, HTTP error trapping, and token accounting.
   - `app/llm/__init__.py`: Dependency injection factory `get_llm_client`.
5. **Business Service Layer**:
   - `app/services/chat.py`: `ChatService` orchestrating prompt execution, model override resolution, and telemetry calculation.
6. **FastAPI Controllers & Ingress**:
   - `app/routers/health.py`: Endpoints for `GET /health` and `GET /health/ready`.
   - `app/routers/chat.py`: Ingress controller for `POST /api/v1/chat`.
   - `app/main.py`: ASGI application factory with lifespan logging, CORS configuration, request correlation middleware (`X-Request-ID`), and route mounting.
7. **Comprehensive Unit Test Suite**:
   - `tests/conftest.py`, `tests/unit/test_config.py`, `tests/unit/test_health.py`, `tests/unit/test_llm_clients.py`, `tests/unit/test_chat_api.py`: 25 automated tests covering settings, health probes, client abstractions, and API validation/error paths.

---

## Why We Built It
Starting an enterprise AI project with direct `openai` client calls or unstructured scripts creates technical debt:
- Vendor lock-in prevents shifting to cost-free local models (Ollama) or private on-premise clusters.
- Unstructured error handling exposes raw Python tracebacks and internal API keys to end-users.
- Tight coupling makes automated testing slow, flaky, and expensive.

Phase 1 provides a clean, decoupled layer where the API framework, business logic, and LLM providers interact only through typed interfaces and dependency injection.

---

## Architecture

```text
Client Application
       │
       ▼ [HTTP POST /api/v1/chat] (with optional X-Request-ID)
┌─────────────────────────────────────────────────────────────────┐
│ FastAPI ASGI Application (app/main.py)                          │
│ ├─ RequestCorrelationMiddleware (Generates or preserves UUID)   │
│ ├─ CORSMiddleware (Allowed origins filter)                     │
│ └─ Global Exception Handlers (Translates domain errors to JSON) │
└────────────────────────────────┬────────────────────────────────┘
                                 │
                                 ▼
┌─────────────────────────────────────────────────────────────────┐
│ Ingress Controller (app/routers/chat.py)                        │
│ └─ Validates ChatRequest schema via Pydantic v2                 │
└────────────────────────────────┬────────────────────────────────┘
                                 │
                                 ▼
┌─────────────────────────────────────────────────────────────────┐
│ Chat Service (app/services/chat.py)                             │
│ └─ Business logic & execution coordination                      │
└────────────────────────────────┬────────────────────────────────┘
                                 │
                                 ▼
┌─────────────────────────────────────────────────────────────────┐
│ Provider-Agnostic LLM Gateway (app/llm/)                        │
│ ├─ BaseLLMClient (Contract)                                     │
│ ├─ MockLLMClient (Deterministic / Offline / CI)                 │
│ └─ OllamaClient (Native local inference over HTTP)              │
└────────────────────────────────┬────────────────────────────────┘
                                 │
                                 ▼
┌─────────────────────────────────────────────────────────────────┐
│ Response Construction & Validation                              │
│ └─ Returns ChatResponse with tokens, duration & correlation ID  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Data Flow
1. **Request Ingress**: Client issues `POST /api/v1/chat` with JSON body: `{"prompt": "Hello", "temperature": 0.7}`.
2. **Correlation Injection**: `RequestCorrelationMiddleware` checks for `X-Request-ID` header; if missing, generates `req-<hex12>` and stores it on `request.state.request_id`.
3. **Pydantic Validation**: FastAPI parses the body into `ChatRequest`. If invalid (e.g. empty prompt or temperature > 2.0), immediately returns HTTP 422.
4. **Service Dispatch**: Router delegates to `ChatService.process_chat(request, request_id)`.
5. **Gateway Execution**: `ChatService` invokes `llm_client.generate(...)`. The factory supplies `MockLLMClient` (in test/dev) or `OllamaClient` (in production).
6. **Telemetry & Response**: Output text, token usage, and latency are packaged into `ChatResponse` and returned with HTTP 200 and header `X-Request-ID`.

---

## Files Created
- `app/__init__.py` (Root package definition)
- `app/config/__init__.py` (Settings package exports)
- `app/config/settings.py` (Pydantic BaseSettings class)
- `app/schemas/__init__.py` (Schemas package exports)
- `app/schemas/health.py` (Health and readiness schemas)
- `app/schemas/chat.py` (Chat request, response, and usage metadata schemas)
- `app/exceptions/__init__.py` (Exceptions package exports)
- `app/exceptions/handlers.py` (Custom domain exceptions and FastAPI exception handlers)
- `app/llm/__init__.py` (LLM gateway exports and client factory)
- `app/llm/base.py` (BaseLLMClient abstract class and LLMResult dataclass)
- `app/llm/mock.py` (Deterministic MockLLMClient)
- `app/llm/ollama.py` (Ollama HTTP client adapter)
- `app/services/__init__.py` (Services package exports)
- `app/services/chat.py` (ChatService orchestrator)
- `app/routers/__init__.py` (Routers package exports)
- `app/routers/health.py` (Liveness and readiness endpoints)
- `app/routers/chat.py` (Chat endpoint controller)
- `app/main.py` (FastAPI app factory and lifespan entrypoint)
- `tests/conftest.py` (Pytest fixtures and test client overrides)
- `tests/unit/test_config.py` (Configuration unit tests)
- `tests/unit/test_health.py` (Health check endpoint tests)
- `tests/unit/test_llm_clients.py` (LLM gateway client unit tests)
- `tests/unit/test_chat_api.py` (Chat endpoint unit and integration tests)
- `docs/phase-reports/phase-1.md` (This phase completion report)

---

## Files Modified
- `pyproject.toml` (Added `pythonpath = ["."]` to pytest options for clean root module discovery)

---

## Important Classes
- `Settings` (`app/config/settings.py`): Pydantic `BaseSettings` object managing environment configurations and validation.
- `BaseLLMClient` (`app/llm/base.py`): Abstract base class defining the provider contract (`generate` and `health_check`).
- `MockLLMClient` (`app/llm/mock.py`): Deterministic mock client supporting simulated latency and simulated errors (`timeout`, connection failures).
- `OllamaClient` (`app/llm/ollama.py`): Asynchronous HTTP adapter for local Ollama instances with error translation.
- `ChatService` (`app/services/chat.py`): Business logic service orchestrating prompt submission and telemetry calculation.
- `RequestCorrelationMiddleware` (`app/main.py`): Starlette ASGI middleware ensuring request ID tracking.

---

## Important Functions
- `get_settings()`: Cached singleton getter returning the global `Settings` object.
- `get_llm_client(settings = Depends(get_settings))`: Dependency injection factory instantiating the configured LLM client.
- `setup_exception_handlers(app)`: Registers domain exception handlers with the FastAPI application.
- `create_app(settings)`: Factory function creating, configuring, and wiring the FastAPI application.

---

## Error Handling
The application separates internal domain exceptions from HTTP transport representations:
- **`LLMTimeoutError`**: Maps cleanly to `HTTP 504 Gateway Timeout` with JSON envelope `{"error": "LLMTimeoutError", "detail": "...", "status_code": 504, "request_id": "..."}`.
- **`LLMProviderError`**: Maps to `HTTP 502 Bad Gateway`.
- **`InvalidModelError`**: Maps to `HTTP 400 Bad Request`.
- **Validation Errors (`RequestValidationError`)**: Built-in FastAPI 422 handler returns exact field locations (`['body', 'prompt']`).
- **Uncaught Server Errors**: Caught by general exception handler returning `HTTP 500` with generic message, preventing stack trace leakage.

---

## Tests
- **Test Files**:
  - `tests/unit/test_phase0_architecture.py` (5 tests)
  - `tests/unit/test_config.py` (3 tests)
  - `tests/unit/test_health.py` (3 tests)
  - `tests/unit/test_llm_clients.py` (7 tests)
  - `tests/unit/test_chat_api.py` (7 tests)
- **Execution Command**: `.\.venv\Scripts\python.exe -m pytest tests/unit -v`
- **Result**: **25 passed in 0.20s (100% PASS)**.

---

## Commands
```bash
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\activate

# 2. Install dependencies
pip install fastapi "uvicorn[standard]" pydantic pydantic-settings httpx pytest pytest-asyncio

# 3. Run complete test suite
python -m pytest tests/unit -v

# 4. Start local development server
python -m app.main
```

---

## Deployment
Phase 1 code is fully prepared for containerization in Phase 2:
- Configuration is strictly 12-factor compliant (read from environment variables).
- Startup and shutdown are governed by standard ASGI `lifespan` handlers.
- Standard liveness (`/health`) and readiness (`/health/ready`) probes are ready for Kubernetes and Docker health checks.

---

## CI/CD
- The test suite executes in **0.20 seconds** completely offline with zero API keys or external services, making it ideal for GitHub Actions pull request CI gates.

---

## Failure Scenarios
1. **Ollama Service Down / Offline**:
   - `OllamaClient` catches `httpx.ConnectError` and raises `LLMProviderError`.
   - The API returns HTTP 502 Bad Gateway with diagnostic JSON rather than crashing the worker.
2. **Slow Inference / High Latency**:
   - `OllamaClient` enforces `llm_timeout_seconds`. If exceeded, `httpx.TimeoutException` triggers `LLMTimeoutError`, returning HTTP 504 Gateway Timeout.
3. **Invalid or Malformed Client JSON**:
   - Pydantic v2 rejects requests missing `prompt` or with `temperature` outside `[0.0, 2.0]` with HTTP 422 before invoking any service logic.

---

## Trade-offs
1. **Mock Client vs Real Ollama in Tests**:
   - *Trade-off*: Testing against `MockLLMClient` does not verify live Ollama GPU weights in unit tests.
   - *Gain*: Unit tests run in 0.20s without requiring 8GB of VRAM or a GPU on CI runners. Live Ollama integration tests are partitioned for end-to-end testing phases.
2. **Singleton Settings Cache (`@lru_cache`)**:
   - *Trade-off*: Updating environment variables at runtime without process restart will not re-read `.env`.
   - *Gain*: Eliminates disk I/O and parsing overhead on every request.

---

## What I Learned
- In FastAPI, parameters without `Depends` are treated as request body fields. Explicit dependency injection (`Depends(get_settings)`) is critical to prevent Pydantic models from being mistakenly exposed as request payloads.
- Structured correlation IDs (`X-Request-ID`) attached via middleware enable seamless distributed tracing across client, ingress, service, and error logs.
- Standardizing the LLM Gateway early decouples business logic from vendor-specific SDK quirks.

---

## 60-Second Interview Explanation
> *"In Phase 1, I built the foundational vertical slice of our Enterprise AI Orchestration Platform. Rather than writing a monolithic script, I engineered a layered architecture: a FastAPI ASGI ingress layer with request correlation middleware, strict Pydantic v2 request/response validation, a business service layer, and a provider-agnostic LLM Gateway. The gateway implements an abstract base client with two concrete adapters: an asynchronous Ollama client for local GPU inference and a deterministic Mock client for offline, zero-cost CI testing. I implemented structured error boundaries converting domain exceptions into RFC-compliant HTTP 502/504 JSON responses, liveness and readiness health probes, and an automated test suite of 25 unit tests that runs in 0.20 seconds."*

---

## Interview Questions
1. **Q: Why use Pydantic Settings instead of `os.getenv()`?**
   - *A*: `os.getenv()` returns untyped strings with no validation, causing silent bugs or runtime `KeyError` crashes deep inside execution. Pydantic Settings validates data types, bounds, and required keys on application startup, failing fast with descriptive diagnostics if configuration is malformed.
2. **Q: How does the application prevent vendor lock-in with LLMs?**
   - *A*: All LLM calls pass through the `BaseLLMClient` interface. Routers and services interact only with this contract (`generate()` returning `LLMResult`). Adding a new provider like OpenAI or Anthropic requires only implementing a new adapter class; zero changes to business services or agent workflows.
3. **Q: What is the difference between `/health` and `/health/ready`?**
   - *A*: `/health` is a **liveness probe** indicating the FastAPI Python process is alive and accepting connections. `/health/ready` is a **readiness probe** verifying whether downstream dependencies (the LLM Gateway, and later database and vector stores) are reachable. Orchestrators like Kubernetes use liveness to restart hung pods, and readiness to route traffic only to healthy instances.
4. **Q: Why is correlation tracking (`X-Request-ID`) important in AI systems?**
   - *A*: AI requests traverse multiple subsystems (API, router, RAG retriever, LLM provider, critic). If an LLM call times out or hallucination occurs, the `X-Request-ID` allows engineers to correlate client reports with exact backend server logs, token costs, and OpenTelemetry spans.
5. **Q: How does `MockLLMClient` benefit enterprise teams?**
   - *A*: It enables developers to build, test, and run continuous integration pipelines completely offline without GPU hardware, paid API keys, or internet access. It also supports simulating specific failure modes (timeouts, network resets) on demand.
6. **Q: Why use FastAPI lifespan handlers instead of `@app.on_event("startup")`?**
   - *A*: `@app.on_event` is deprecated in modern Starlette/FastAPI. Lifespan context managers (`asynccontextmanager`) provide clean, bidirectional resource initialization and cleanup around the `yield` statement, guaranteeing teardown logic runs during graceful shutdown.
7. **Q: How are domain exceptions handled?**
   - *A*: Custom domain exceptions (`LLMProviderError`, `LLMTimeoutError`) inherit from `AppBaseException`. Global exception handlers intercept them and format clean JSON envelopes containing error codes, messages, and correlation IDs, preventing raw stack traces from reaching callers.
8. **Q: Why is token usage tracking built into the schema from day one?**
   - *A*: AI applications incur direct operational costs. Tracking `prompt_tokens`, `completion_tokens`, and `duration_ms` on every response enables rate-limiting, cost accounting, and latency profiling across all downstream phases.
9. **Q: How does FastAPI dependency injection improve testability?**
   - *A*: Using `app.dependency_overrides[get_llm_client] = lambda: mock_client` allows automated tests to swap real network clients with mock clients without monkey-patching or altering production code.
10. **Q: What happens when an LLM inference call times out?**
    - *A*: The client catches the timeout, raises `LLMTimeoutError`, and the global exception handler returns `HTTP 504 Gateway Timeout` with the correlation ID, allowing the client to retry or fail over cleanly.

---

## Understanding Checklist
- [x] I understand the layered separation: Router -> Service -> Gateway -> Provider.
- [x] I understand how Pydantic Settings parses and validates environment variables.
- [x] I understand the role of correlation IDs (`X-Request-ID`) in distributed tracing.
- [x] I understand how dependency injection enables test isolation.
- [x] I understand the difference between liveness and readiness probes.
- [x] I understand how domain exceptions are mapped to HTTP status codes (502, 504).
- [x] I understand why a deterministic mock client is essential for CI/CD.

---

## Known Limitations
- Model routing is static (Phase 1 connects to default model; intelligent routing arrives in Phase 4).
- Request state is stateless in RAM (relational persistence arrives in Phase 14).
- Hybrid search and agent graphs will be added in upcoming phases.

---

## Next Phase
**CI/CD Pipeline & Phase 2 — Docker and First Real Deployment**:
- Implement GitHub Actions PR validation pipeline (`.github/workflows/ci.yml`).
- Create production multi-stage `Dockerfile` and `docker-compose.yml`.
- Deploy and verify the containerized application.
