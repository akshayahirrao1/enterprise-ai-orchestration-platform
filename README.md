# Enterprise AI Orchestration & Autonomous Workflow Platform

> **A production-oriented AI Engineering platform demonstrating LLM gateways, intelligent model routing, multi-agent coordination, hybrid RAG with reranking, self-healing workflows, MCP integration, strict security guardrails, async worker queues, deep observability, and automated evaluation.**

[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/Docker-Enabled-2496ED.svg?logo=docker&logoColor=white)](https://www.docker.com/)

---

## 1. Project Vision

This platform is **not** a basic chatbot or superficial wrapper. It is a robust, production-grade **Enterprise AI Orchestrator** engineered to address the core challenges of enterprise AI adoption:

- **Non-Deterministic Compute Containment**: Treating LLMs as untrusted, stochastic components wrapped within deterministic graph state machines, schema validation, and guardrails.
- **Provider Independence**: A unified LLM Gateway prioritizing local-first models (Ollama) with automated fallbacks to cloud providers, completely isolating business logic from vendor lock-in.
- **Controlled Autonomy**: Multi-agent workflows with explicit state transitions, bounded iteration quotas, and critic-guided self-healing loops to eliminate infinite recursion and hallucinations.
- **High-Assurance Retrieval (RAG)**: Hybrid search (dense vector + sparse BM25), cross-encoder reranking, and citation-grounded verification.
- **Production Operations**: Asynchronous task distribution (RabbitMQ), sub-millisecond caching and rate-limiting (Redis), relational audit persistence (PostgreSQL), and complete OpenTelemetry/Prometheus observability.

---

## 2. High-Level Architecture

```
User / Client Application
          |
          v [HTTPS / REST / SSE]
    FastAPI Ingress (AuthN / AuthZ / Rate Limiting / Guardrails)
          |
          v
   AI Orchestrator (Task Classifier & Workflow Router)
          |
          +-------------------------------------------------------+
          |                                                       |
          v                                                       v
  LangGraph Workflow Engine                            Intelligent Model Router
  (Stateful Cyclical Graphs)                           (Latency, Cost & Capability Matching)
          |                                                       |
   +------+-----------------------+                               v
   |      |                       |                       LLM Gateway
   v      v                       v                       (Ollama / Cloud Fallback)
Research Retrieval              Critic
Agent    Agent                  Agent
   |      |                       |
   |      +--> Hybrid RAG         +--> Self-Healing Loop
   |           (Qdrant + BM25)         (Pass: Finalize | Fail: Reformulate)
   v
Tools & MCP Registry (Calculator, File Search, DB Query)

================================================================================
Infrastructure:   PostgreSQL (Audit/State) | Redis (Cache) | RabbitMQ (Async)
Operations:       OpenTelemetry | Prometheus | PyTest Suites | CI/CD
```

---

## 3. Technology Stack & Architectural Decisions

| Layer | Technology | Primary Rationale | Decision Record |
|---|---|---|---|
| **API Framework** | FastAPI + Uvicorn | Native async I/O, Pydantic v2 validation, OpenAPI docs | [ADR-001](docs/decisions/ADR-001-fastapi-backend-framework.md) |
| **Workflow Engine** | LangGraph | Cyclical graphs, typed state transitions, self-healing loops | [ADR-002](docs/decisions/ADR-002-langgraph-stateful-orchestration.md) |
| **Relational Store** | PostgreSQL + asyncpg | ACID transactions, audit logs, JSONB execution payloads | [ADR-003](docs/decisions/ADR-003-postgresql-persistence-and-audit.md) |
| **In-Memory Cache** | Redis | Response memoization, distributed sliding-window rate limiting | [ADR-004](docs/decisions/ADR-004-redis-caching-and-rate-limiting.md) |
| **Message Broker** | RabbitMQ + aio-pika | Durable asynchronous queuing, worker prefetch, backpressure | [ADR-005](docs/decisions/ADR-005-rabbitmq-asynchronous-worker-queues.md) |
| **Vector Engine** | Qdrant | Ultra-low latency Rust engine, hybrid search, payload filtering | [ADR-006](docs/decisions/ADR-006-qdrant-vector-database.md) |
| **LLM Gateway** | Ollama + Adapters | Local-first data privacy, zero-cost development, failover | [ADR-007](docs/decisions/ADR-007-local-first-llm-gateway-ollama.md) |

---

## 4. Phase-by-Phase Implementation Roadmap

The platform is engineered systematically across distinct phases:

- [x] **Phase 0 — Definition & Architecture**: Complete architecture specs, ADRs, schemas, and foundational standards.
- [ ] **Phase 1 — Minimal FastAPI AI Service**: Ingress, health probes, Pydantic validation, LLM Gateway slice, unit tests.
- [ ] **CI/CD Pipeline**: GitHub Actions workflows for linting, testing, type-checking, and container validation.
- [ ] **Phase 2 — Docker & First Deployment**: Multi-stage Dockerfile, docker-compose orchestration, production readiness.
- [ ] **Phase 3 — LLM Gateway**: Timeouts, exponential retries, provider adapters, structured error boundaries.
- [ ] **Phase 4 — Model Router**: Dynamic model selection based on task classification, complexity, and latency SLAs.
- [ ] **Phase 5 — Tool Registry & Permissions**: Sandboxed execution, typed schemas, and RBAC authorization.
- [ ] **Phase 6 — Complete RAG Subsystem**: Document ingestion, chunking, dense + sparse hybrid retrieval, cross-encoder reranking.
- [ ] **Phase 7 — RAG Evaluation**: Evaluation dataset, Recall@K, MRR, nDCG, and groundedness benchmarking.
- [ ] **Phase 8 — LangGraph Workflow Engine**: Graph state management, conditional edges, and execution visualization.
- [ ] **Phase 9 — Multi-Agent Coordination**: Research, Retrieval, Analysis, Critic, and Finalizer specialized agents.
- [ ] **Phase 10 — Self-Healing RAG**: Dynamic critic evaluation, automated query reformulation, and bounded recovery loops.
- [ ] **Phase 11 — Memory**: Short-term conversational context, persistent facts, and semantic memory indexing.
- [ ] **Phase 12 — Policy Engine & Guardrails**: Prompt injection defense, PII scrubbing, token quotas, and policy enforcement.
- [ ] **Phase 13 — Model Context Protocol (MCP)**: Standards-compliant external resources and dynamic tool discovery.
- [ ] **Phase 14 — PostgreSQL Persistence**: Alembic migrations, conversation checkpoints, tool audit logs.
- [ ] **Phase 15 — Redis Caching**: Response memoization, retrieval cache, distributed rate limiting.
- [ ] **Phase 16 — RabbitMQ Async Workers**: Background task queuing, worker consumers, and job polling.
- [ ] **Phase 17 — Observability**: OpenTelemetry tracing, Prometheus metrics, and structured JSON logs.
- [ ] **Phase 18 — Evaluation Platform**: Automated regression testing and continuous quality monitoring.
- [ ] **Phase 19 — Failure Testing**: Chaos engineering (LLM outages, DB downtime, timeouts, network partitions).
- [ ] **Phase 20 — Security Testing**: Penetration tests, injection attacks, permission bypass validations.
- [ ] **Phase 21 — Load Testing**: Concurrency benchmarks (10, 25, 50, 100 concurrent workers) and latency profiling.
- [ ] **Phase 22 — Production Deployment**: Multi-environment deployment workflows and zero-downtime rollouts.
- [ ] **Phase 23 — Reliability & Recovery**: Circuit breakers, dead-letter exchanges, and graceful degradation.
- [ ] **Phase 24 — Portfolio Hardening**: Final performance optimization, documentation hardening, and presentation readiness.

---

## 5. Repository Structure

```
ai-orchestration-platform/
├── app/                        # Application source code
│   ├── agents/                 # Specialized agent definitions (Research, Critic, etc.)
│   ├── auth/                   # Authentication & RBAC authorization
│   ├── cache/                  # Redis caching & distributed rate limiting
│   ├── clients/                # External service clients (Ollama, Qdrant, etc.)
│   ├── config/                 # Pydantic Settings & environment loaders
│   ├── database/               # PostgreSQL async connection & session management
│   ├── exceptions/             # Standardized domain error classes
│   ├── llm/                    # Provider-agnostic LLM Gateway & model adapters
│   ├── messaging/              # RabbitMQ connection & worker task queues
│   ├── memory/                 # Short-term, long-term & semantic memory managers
│   ├── models/                 # SQLAlchemy ORM database models
│   ├── orchestrator/           # Task routing & model dispatching
│   ├── policies/               # Security guardrails, injection filters & token quotas
│   ├── repositories/           # Data access layer for database models
│   ├── routers/                # FastAPI endpoint controllers
│   ├── schemas/                # Pydantic input/output schemas
│   ├── services/               # Core business logic services
│   ├── tools/                  # Tool Registry & sandboxed functions
│   ├── vector/                 # Vector store client, embeddings & hybrid search
│   ├── workflows/              # LangGraph workflow definitions & state schemas
│   └── main.py                 # FastAPI ASGI application entrypoint
├── evaluation/                 # Automated evaluation suite
│   ├── datasets/               # Benchmark ground truth QA pairs
│   ├── metrics/                # RAG & agent evaluation metrics
│   ├── judges/                 # LLM-as-a-judge evaluators
│   └── runners/                # Batch evaluation execution scripts
├── tests/                      # Automated test suites
│   ├── unit/                   # Fast, isolated business logic tests
│   ├── integration/            # Component & boundary integration tests
│   ├── e2e/                    # Complete end-to-end user workflow tests
│   ├── failure/                # Chaos & resilience tests
│   ├── security/               # Prompt injection & authorization tests
│   └── load/                   # Concurrency & load benchmark scripts
├── docs/                       # Architecture documentation & ADRs
│   ├── architecture/           # Deep-dive design & data flow documents
│   ├── decisions/              # Architecture Decision Records (ADRs)
│   └── phase-reports/          # Detailed phase completion reports
├── docker/                     # Dockerfiles & service configurations
├── .github/workflows/          # CI/CD pipeline definitions
├── .env.example                # Canonical environment configuration template
├── pyproject.toml              # Project dependencies and tool configurations
└── README.md                   # Project overview & documentation
```

---

## 6. Quick Start & Setup

### Prerequisites
- **Python**: `>= 3.11` (Python 3.11 - 3.14 supported)
- **Git**
- **Docker & Docker Compose** (Optional for local services)
- **Ollama** (Recommended for local LLM inference)

### 1. Clone & Configure Environment
```bash
git clone <repository-url>
cd enterprise_ai_orchestration_platform
copy .env.example .env
```

### 2. Install Dependencies
```bash
# Using standard pip
pip install -e ".[dev]"
```

### 3. Run Verification Tests
```bash
pytest tests/unit -v
```

---

## 7. Architectural Decisions (ADR Index)

All critical architectural decisions are formally documented in [docs/decisions/](docs/decisions/):
- [ADR-001: FastAPI for Ingress Layer](docs/decisions/ADR-001-fastapi-backend-framework.md)
- [ADR-002: LangGraph for Stateful Multi-Agent Orchestration](docs/decisions/ADR-002-langgraph-stateful-orchestration.md)
- [ADR-003: PostgreSQL for Relational Persistence & Auditability](docs/decisions/ADR-003-postgresql-persistence-and-audit.md)
- [ADR-004: Redis for Low-Latency Caching & Rate Limiting](docs/decisions/ADR-004-redis-caching-and-rate-limiting.md)
- [ADR-005: RabbitMQ for Asynchronous Worker Queues](docs/decisions/ADR-005-rabbitmq-asynchronous-worker-queues.md)
- [ADR-006: Qdrant as the Dedicated Vector Database](docs/decisions/ADR-006-qdrant-vector-database.md)
- [ADR-007: Local-First LLM Gateway with Ollama](docs/decisions/ADR-007-local-first-llm-gateway-ollama.md)
