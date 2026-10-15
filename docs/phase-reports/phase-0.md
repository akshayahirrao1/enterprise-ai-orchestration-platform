# Phase 0 — Definition and Architecture

## Objective
The objective of Phase 0 is to establish the architectural foundation, governance standards, system boundaries, technology decisions, and operational blueprints for the Enterprise AI Orchestration Platform before writing runtime application code. This prevents architectural debt, ensures vendor independence, and defines clear contracts across all subsystems.

---

## What We Built
1. **Core Architectural Specifications**:
   - `docs/architecture/system-overview.md`: Complete blueprint detailing the 5 core subsystems (FastAPI Ingress & Guardrails, AI Orchestrator & Workflows, LLM Gateway & Model Router, Persistence & Memory, and Observability & Telemetry).
   - `docs/architecture/data-flow.md`: In-depth sequence flows detailing synchronous request lifecycles, self-healing RAG loops, asynchronous worker job pipelines, and the strongly typed LangGraph `WorkflowState` schema.
2. **7 Architectural Decision Records (ADRs)**:
   - `ADR-001`: FastAPI for ASGI Ingress Layer and API contracts.
   - `ADR-002`: LangGraph for stateful, cyclical, multi-agent workflow orchestration.
   - `ADR-003`: PostgreSQL + asyncpg for ACID transactional persistence and audit logs.
   - `ADR-004`: Redis for sub-millisecond response memoization and sliding-window rate limiting.
   - `ADR-005`: RabbitMQ + aio-pika for durable asynchronous work distribution and backpressure control.
   - `ADR-006`: Qdrant for low-latency vector similarity search, hybrid search, and payload-level authorization filtering.
   - `ADR-007`: Provider-Agnostic LLM Gateway prioritizing local Ollama models with automated cloud fallbacks.
3. **Repository Configuration & Foundations**:
   - `pyproject.toml`: Modern Python packaging specification targeting Python `>=3.11` with modular dependency groups (`db`, `cache`, `messaging`, `vector`, `workflows`, `observability`, `dev`).
   - `.env.example`: Comprehensive environment configuration template covering application, security, models, databases, message queues, and telemetry.
   - `.gitignore`: Production-grade ignore rules preventing secret leakage, cache contamination, and binary artifact tracking.
   - `README.md`: Central portfolio centerpiece documentation containing the 25-phase roadmap, architectural diagrams, quick start guides, and ADR index.
4. **Architectural Verification Test Suite**:
   - `tests/unit/test_phase0_architecture.py`: Automated test suite verifying that all architectural documents, ADR standards, environment keys, and packaging definitions strictly adhere to specification.

---

## Why We Built It
In enterprise AI engineering, starting directly with ad-hoc prompt scripts or vendor-locked wrappers leads to catastrophic maintenance problems:
- Hardcoded proprietary APIs (e.g. OpenAI) create vendor lock-in, leak private enterprise data, and run up massive API bills during testing.
- Black-box agent frameworks produce infinite tool-calling loops and non-deterministic failures that cannot be audited.
- Monolithic architectures break when attempting to add asynchronous job processing, hybrid vector search, or distributed caching.

By defining explicit ADRs, state schemas, and architectural boundaries in Phase 0, we guarantee that every subsequent component (from the minimal FastAPI service to multi-agent self-healing RAG) fits into an auditable, resilient, and enterprise-grade system.

---

## Architecture
The system is partitioned into clean, decoupled layers:
- **Ingress & Security Layer**: FastAPI, Pydantic v2 schemas, JWT/API Key auth, sliding-window rate limiting, and prompt injection filters.
- **Orchestration Layer**: LangGraph cyclical execution engine executing specialized agents (Research, Retrieval, Analysis, Critic, Finalizer) with strict loop guards.
- **LLM Gateway Layer**: Unified abstraction layer routing prompts to local Ollama instances or cloud fallbacks with automated Tenacity retries and timeouts.
- **RAG & Knowledge Layer**: Hybrid search combining dense embeddings in Qdrant with sparse BM25 lexical ranking and cross-encoder reranking.
- **State & Infrastructure Layer**: PostgreSQL for durable records and audit trails; Redis for sub-millisecond caching; RabbitMQ for long-running batch jobs.

---

## Data Flow
1. **Synchronous Query**: `Client -> Ingress (Auth + Rate Check) -> Task Router -> Workflow Engine -> RAG Retrieval -> LLM Gateway -> Critic Verification -> Finalizer -> Client`.
2. **Self-Healing Loop**: If the Critic Agent detects hallucinations or low citation groundedness (< 0.75), the state machine increments `retry_count` and transitions to `Reformulate Query -> Retrieve -> Regenerate`. Bounded strictly to `MAX_RETRIES = 2`.
3. **Asynchronous Batch Processing**: `Client -> POST /async-job -> FastAPI publishes to RabbitMQ -> 202 Accepted returned -> Worker consumes job -> LangGraph executes -> Results persisted to PostgreSQL -> Client polls/receives webhook`.

---

## Files Created
- `.gitignore` (Root git exclusion specifications)
- `.env.example` (Exhaustive configuration template)
- `pyproject.toml` (Project metadata, dependencies, packaging rules)
- `README.md` (Main repository documentation)
- `docs/architecture/system-overview.md` (System architecture blueprint)
- `docs/architecture/data-flow.md` (Sequence flows, self-healing cycles, and state schema)
- `docs/decisions/ADR-001-fastapi-backend-framework.md` (ADR for FastAPI)
- `docs/decisions/ADR-002-langgraph-stateful-orchestration.md` (ADR for LangGraph)
- `docs/decisions/ADR-003-postgresql-persistence-and-audit.md` (ADR for PostgreSQL)
- `docs/decisions/ADR-004-redis-caching-and-rate-limiting.md` (ADR for Redis)
- `docs/decisions/ADR-005-rabbitmq-asynchronous-worker-queues.md` (ADR for RabbitMQ)
- `docs/decisions/ADR-006-qdrant-vector-database.md` (ADR for Qdrant)
- `docs/decisions/ADR-007-local-first-llm-gateway-ollama.md` (ADR for Local-First LLM Gateway)
- `tests/unit/test_phase0_architecture.py` (Unit tests for architectural integrity)
- `docs/phase-reports/phase-0.md` (This document)

---

## Files Modified
None (Phase 0 was built from an empty repository).

---

## Important Classes
- `TestPhase0Architecture` (in `tests/unit/test_phase0_architecture.py`): Automated test suite inheriting from `unittest.TestCase` that verifies file presence, ADR section completeness, environment key declarations, and TOML syntax.

---

## Important Functions
- `test_core_configuration_files_exist()`: Verifies critical root files (`README.md`, `.gitignore`, `.env.example`, `pyproject.toml`).
- `test_architecture_documentation_exists()`: Confirms architectural specs are present.
- `test_architectural_decision_records()`: Enforces that all 7 ADRs exist and conform to the 5 mandatory ADR sections.
- `test_env_example_has_critical_keys()`: Validates that all critical infrastructure environment variables are declared in `.env.example`.
- `test_pyproject_toml_is_valid()`: Parses `pyproject.toml` using Python's standard `tomllib` to ensure dependency sanity.

---

## Error Handling
In Phase 0, error handling is established through design standards:
- **Environment Failures**: Validated on application startup via Pydantic Settings (`BaseSettings`), raising immediate descriptive configuration errors rather than runtime `KeyError` crashes.
- **Provider Failures**: Handled via the LLM Gateway specification using retry backoffs, fallback models, and structured domain exceptions (`LLMProviderError`, `LLMTimeoutError`).
- **State Loop Exhaustion**: Handled in workflow graphs via explicit iteration bounds preventing runaway loops.

---

## Tests
- **Test File**: `tests/unit/test_phase0_architecture.py`
- **Execution**: Ran via `python -m unittest tests/unit/test_phase0_architecture.py`
- **Result**: 5 tests ran in 0.002s, 0 failures, 0 errors (100% PASS).

---

## Commands
```bash
# Initialize Git repository
git init

# Run architectural verification test suite
python -m unittest tests/unit/test_phase0_architecture.py

# View Git status
git status
```

---

## Deployment
Phase 0 defines the deployment strategy:
- Multi-environment readiness: Development (local Docker Compose), Staging, and Production.
- All services (FastAPI, PostgreSQL, Redis, RabbitMQ, Qdrant, Ollama) will be fully containerized in subsequent phases.
- Zero local dependencies required beyond Docker and Python.

---

## CI/CD
Phase 0 sets the stage for CI/CD:
- `pyproject.toml` configures Ruff for linting/formatting and pytest for test discovery.
- The unit test suite established in Phase 0 will be the first gate in the upcoming GitHub Actions CI pipeline.

---

## Failure Scenarios
1. **Missing Configuration Parameter**:
   - *Scenario*: A developer forgets to provide `OLLAMA_BASE_URL` or `SECRET_KEY`.
   - *Design Defense*: Pydantic Settings validates all fields at boot, exiting with a clear error specifying the missing variable.
2. **ADR Drift / Missing Architectural Standard**:
   - *Scenario*: A contributor introduces an ad-hoc dependency without architectural consensus.
   - *Design Defense*: `test_phase0_architecture.py` fails if ADR structure or core documents are corrupted or missing.

---

## Trade-offs
1. **Specification Depth vs. Speed**:
   - *Trade-off*: Spending time documenting 7 ADRs and exhaustive state schemas before coding delays the first endpoint by a short period.
   - *Gain*: Prevents architectural rewrites, guarantees alignment, and provides high-value portfolio documentation that directly answers interview questions.
2. **Qdrant vs. pgvector**:
   - *Trade-off*: Running Qdrant requires an extra container instead of reusing PostgreSQL.
   - *Gain*: Decouples vector indexing compute/RAM from relational transactions, provides native sparse-dense hybrid search, and avoids database lock contention.

---

## What I Learned
- Structuring an enterprise AI platform requires treating LLMs as external, non-deterministic compute nodes rather than simple function calls.
- ADRs are crucial in enterprise systems to record not just what was chosen, but why alternatives were rejected.
- Decoupling orchestration (LangGraph) from API ingress (FastAPI) and model providers (LLM Gateway) enables resilience, testability, and cost control.

---

## 60-Second Interview Explanation
> "In Phase 0, I designed the complete architecture for an Enterprise AI Orchestration Platform. Rather than building a fragile script or wrapper, I engineered a decoupled, production-oriented system. The platform consists of an asynchronous FastAPI ingress layer with security and rate-limiting guardrails, a stateful LangGraph orchestrator coordinating specialized agents with self-healing recovery loops, a provider-agnostic LLM Gateway prioritizing local Ollama models with cloud failovers, a hybrid Qdrant RAG pipeline with cross-encoder reranking, and an infrastructure backbone backed by PostgreSQL for auditability, Redis for caching, and RabbitMQ for asynchronous workloads. I documented the design through comprehensive architecture specs and 7 formal Architecture Decision Records, backed by automated repository verification tests."

---

## Interview Questions
1. **Q: Why separate the LLM Gateway from the Workflow Orchestrator?**
   - *A*: Separation of concerns. The orchestrator manages business logic, agent state, and graph edges. The LLM Gateway manages transport-level concerns: provider translation, authentication, timeouts, retries, cost tracking, and model failovers. If OpenAI or Ollama changes their API or experiences an outage, only the gateway adapter is impacted.
2. **Q: Why use LangGraph instead of linear chains or open-ended multi-agent chat?**
   - *A*: Linear chains (DAGs) cannot handle cyclical workflows like self-healing RAG where an answer fails a critic check and loops back for query reformulation. Conversely, unconstrained multi-agent chat frameworks often loop infinitely, generating high latency and unpredictable costs. LangGraph provides strictly typed, inspectable state graphs with bounded iteration controls.
3. **Q: Why did you choose Qdrant over pgvector?**
   - *A*: While pgvector is convenient, vector similarity search with HNSW graphs is memory-intensive and CPU-heavy. In an enterprise system, vector searches should not compete with transactional OLTP queries for database resources. Qdrant is built in Rust, optimized for high-throughput vector search, and natively supports hybrid dense-sparse search and metadata payload filtering.
4. **Q: How does the system handle an LLM outage?**
   - *A*: The LLM Gateway catches network timeouts and HTTP errors, executes bounded exponential retries via Tenacity, and if the primary model remains unavailable, falls back automatically to a secondary pre-configured model before raising a structured domain exception.
5. **Q: What is the purpose of the Critic Agent in the RAG loop?**
   - *A*: The Critic Agent acts as an automated hallucination check. It compares the generated answer against the retrieved chunks to calculate a citation faithfulness score. If the score is below the threshold, the workflow enters a bounded self-healing cycle rather than returning unverified information.
6. **Q: Why do you need both Redis and PostgreSQL?**
   - *A*: They serve distinct latency and persistence profiles. PostgreSQL provides durable, ACID-compliant relational storage for user accounts, complete execution histories, and audit trails. Redis provides sub-millisecond in-memory caching for repeated LLM responses, embeddings, and atomic sliding-window rate limiting.
7. **Q: When would you use RabbitMQ instead of processing in FastAPI?**
   - *A*: For long-running, CPU-intensive tasks such as ingesting and chunking thousands of documents, running multi-source competitive research, or executing evaluation benchmarks over large datasets. Running these in the web process blocks threads and risks HTTP 504 timeouts; RabbitMQ decouples execution and provides worker backpressure.
8. **Q: Why is local-first (Ollama) preferred for this architecture?**
   - *A*: Local-first ensures data privacy (sensitive corporate policies never leave the infrastructure), eliminates API costs during local development and continuous integration testing, and removes external network latency. Cloud models remain available via pluggable adapters.
9. **Q: How do you prevent agents from running into infinite execution loops?**
   - *A*: The LangGraph state schema tracks an `iteration_count`. Conditional edges check this count against `MAX_AGENT_ITERATIONS` (e.g., 5). If reached, the graph forcefully transitions to a finalizer node that returns a controlled partial response with a clear diagnostic reason.
10. **Q: What is an Architecture Decision Record (ADR) and why use them?**
    - *A*: An ADR is a structured document capturing a significant architectural decision, its business and technical context, alternatives considered and rejected, and positive/negative trade-offs. It creates institutional memory and ensures transparent architectural governance.

---

## Understanding Checklist
- [x] I understand why FastAPI was chosen over Flask and Django for high-concurrency async workloads.
- [x] I understand the difference between a DAG (linear) and a cyclical state graph (LangGraph) for self-healing loops.
- [x] I understand why PostgreSQL is used for durability/auditing while Redis is used for ephemeral caching/rate-limiting.
- [x] I understand why RabbitMQ with AMQP work queues is necessary for asynchronous, long-running agent workflows.
- [x] I understand how Qdrant provides hybrid search and payload filtering isolated from the relational database.
- [x] I understand the local-first LLM gateway strategy and how it protects privacy and eliminates development costs.
- [x] I understand the role of ADRs in professional software engineering.

---

## Known Limitations
- Application code is not yet implemented (scheduled for Phase 1).
- External infrastructure containers (PostgreSQL, Redis, RabbitMQ, Qdrant, Ollama) will be provisioned in upcoming containerization and persistence phases.

---

## Next Phase
**Phase 1 — Minimal FastAPI AI Service**:
- Build the initial vertical slice: Client -> FastAPI -> Service -> LLM Gateway -> Local LLM -> Response.
- Implement `/health` and `/api/v1/chat`.
- Add Pydantic Settings configuration, structured schemas, basic error handling, and unit tests.
