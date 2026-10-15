# System Architecture Overview

## 1. Executive Summary & Vision

The **Enterprise AI Orchestration Platform** is an enterprise-grade, production-oriented backend system designed to dynamically coordinate Large Language Models (LLMs), autonomous specialized agents, Retrieval-Augmented Generation (RAG) pipelines, Model Context Protocol (MCP) tool integrations, and asynchronous job workers.

Unlike simplistic wrapper demos or monolithic chat scripts, this platform treats LLMs as untrusted, non-deterministic compute primitives wrapped inside rigorous engineering harnesses:
- **Intelligent Routing**: Dynamic task classification and capability-matched model dispatching.
- **Controlled Autonomy**: Explicit state machine graphs (LangGraph) with strict loop guards, iteration quotas, and critic verification.
- **Multi-layered Guardrails**: Backend-enforced authorization, token/call limits, prompt injection mitigation, and citation-grounded output validation.
- **Resilience & Self-Healing**: Bounded retries, query reformulation, automated fallback models, and circuit breaking.
- **Deep Observability**: End-to-end distributed tracing, Prometheus metrics, structured audit logs, and automated RAG evaluation.

---

## 2. Target Architecture Diagram

```
+----------------------------------------------------------------------------------------------------+
|                                         Clients & Consumers                                         |
|                           (Enterprise Web UI / CLI / External Webhooks)                            |
+----------------------------------------------------------------------------------------------------+
                                                   |
                                                   v [HTTPS / REST / SSE / WebSockets]
+----------------------------------------------------------------------------------------------------+
|                                      FastAPI Ingress Layer                                         |
|  - Correlation ID / Request ID Injection                                                           |
|  - AuthN / AuthZ (API Key / OAuth2 Bearer / Role-Based Access Control: USER, ENGINEER, ADMIN)      |
|  - Global Rate Limiting (Redis Token Bucket)                                                       |
|  - Pydantic Schema Validation & Sanitization                                                       |
|  - Prompt Injection & Secret Detection Filter                                                      |
+----------------------------------------------------------------------------------------------------+
                                                   |
                                                   v
+----------------------------------------------------------------------------------------------------+
|                                    AI Orchestration Layer                                          |
|                                                                                                    |
|  +-------------------------+     +--------------------------+     +-----------------------------+  |
|  |       Task Router       | --> |   Workflow Engine (Graph) | --> |   Model Router (Heuristic   |  |
|  | - Classifies Intent     |     | - LangGraph State Nodes  |     |   + Latency/Cost-aware)     |  |
|  | - Direct / RAG / Agent  |     | - Cyclical Transition    |     | - Fast / Standard / Strong  |  |
|  +-------------------------+     +--------------------------+     +-----------------------------+  |
|                                                |                                                   |
|                +-------------------------------+-------------------------------+                   |
|                |                               |                               |                   |
|                v                               v                               v                   |
|    +-----------------------+       +-----------------------+       +-----------------------+       |
|    |    Research Agent     |       |    Retrieval Agent    |       |    Analysis Agent     |       |
|    | - Synthesis & Plan    |       | - Hybrid Search       |       | - Reasoning & Extract |       |
|    +-----------------------+       +-----------------------+       +-----------------------+       |
|                |                               |                               |                   |
|                +-------------------------------+-------------------------------+                   |
|                                                |                                                   |
|                                                v                                                   |
|                                    +-----------------------+                                       |
|                                    |  Critic & Grounding   | <---+ (Self-Healing Loop:             |
|                                    | - Citation Verifier   |     |  Reformulate Query & Retry)     |
|                                    | - Faithfulness Score  | ----+                                 |
|                                    +-----------------------+                                       |
|                                                | (Pass)                                            |
|                                                v                                                   |
|                                    +-----------------------+                                       |
|                                    |    Finalizer Agent    |                                       |
|                                    | - Structured Output   |                                       |
|                                    +-----------------------+                                       |
+----------------------------------------------------------------------------------------------------+
         |                                       |                                   |
         v                                       v                                   v
+------------------+                   +--------------------+             +--------------------+
|   LLM Gateway    |                   | Tool & MCP Registry|             |  RAG Subsystem     |
| - Provider Abstr.|                   | - Safe Calculator  |             | - Qdrant Vector DB |
| - Local Ollama   |                   | - File / DB Search |             | - Sparse BM25      |
| - Cloud Fallback |                   | - Permissions Gate |             | - Flashrank Rerank |
| - Tenacity Retry |                   | - MCP Server Comm. |             | - Chunk Metadata   |
+------------------+                   +--------------------+             +--------------------+
         |                                       |                                   |
+----------------------------------------------------------------------------------------------------+
|                                 Infrastructure & State Layer                                        |
|  - PostgreSQL: Users, Conversations, Execution Logs, Audit Trail, Evaluation Results               |
|  - Redis: Response Cache, Semantic Retrieval Cache, Distributed Locks, Sliding Rate Limits        |
|  - RabbitMQ: Async Long-Running Research Workflows, Document Ingestion Queue, Eval Queue           |
+----------------------------------------------------------------------------------------------------+
|                                  Observability & Telemetry                                         |
|  - OpenTelemetry (Traces) | Prometheus (Metrics: Latency P50/P95/P99, Errors) | Structured Logs    |
+----------------------------------------------------------------------------------------------------+
```

---

## 3. Subsystem Breakdown & Domain Responsibilities

### 3.1. Ingress & Security Subsystem (`app/routers`, `app/auth`, `app/policies`)
- **FastAPI Core**: Asynchronous ASGI application handling HTTP requests, streaming server-sent events (SSE), and health endpoints.
- **Security Interceptor**: Validates API keys/JWTs, extracts tenant/user context, and maps authenticated callers to RBAC permissions.
- **Policy Engine**: Decoupled from LLM instructions. Pre-execution filters check for prompt injection signatures and unauthorized tool requests; post-execution filters verify privacy compliance (PII masking) and enforce structured schema compliance.

### 3.2. AI Orchestrator & Workflow Engine (`app/orchestrator`, `app/workflows`, `app/agents`)
- **Task Router**: Fast classifier node routing incoming requests into optimal pipelines:
  - *Direct Chat*: Simple queries requiring no retrieval or external compute.
  - *Policy & RAG*: Documented enterprise queries requiring citation and hybrid search.
  - *Multi-Agent Investigation*: Complex research, log analysis, or code reasoning requiring multi-step tool calls.
- **LangGraph Workflows**: Cyclical computation graph representing workflow state. Graph states are strictly typed, serializable, and persisted across steps.
- **Specialized Agents**:
  - *Research Agent*: Deconstructs open-ended queries into investigative sub-questions.
  - *Retrieval Agent*: Executes dense + sparse searches across vector and lexical stores.
  - *Analysis Agent*: Evaluates retrieved fragments and prepares synthetic findings.
  - *Critic Agent*: Verifies whether claims in the generated draft are grounded by cited sources. Rejects hallucinations and triggers query reformulation.
  - *Finalizer Agent*: Formats the verified answer into the final structured schema with explicit citation footnotes.

### 3.3. LLM Gateway & Model Router (`app/llm`)
- **Provider-Agnostic Interface**: Abstract base class (`BaseLLMClient`) shielding internal business logic from third-party vendor APIs.
- **Adapters**:
  - `OllamaClient`: Direct communication with local inference server (e.g., Llama 3.2, Mistral).
  - `OpenAIClient`: Optional adapter for cloud-hosted models.
  - `MockLLMClient`: Deterministic fixture for reproducible testing without live hardware dependencies.
- **Model Router**: Evaluates task complexity, context length, latency SLAs, and cost profiles to select between fast (1B-3B) and capable (7B-70B) models.
- **Reliability Harness**: Tenacity-powered exponential backoff retries, request timeout controls, and automated fallback failover.

### 3.4. Tools & MCP Subsystem (`app/tools`)
- **Tool Protocol**: Every tool provides explicit JSON schema definition, typed inputs, execution timeouts, error isolation, and required permission scopes.
- **Tool Registry**: Dynamic catalog exposing authorized tools to agents.
- **Model Context Protocol (MCP)**: Standards-compliant integration for exposing external data resources, file trees, and system prompts to agents.

### 3.5. RAG & Knowledge Retrieval Subsystem (`app/vector`)
- **Ingestion Pipeline**: Document parsing, semantic chunking, and deterministic hash generation for deduplication.
- **Hybrid Retrieval**: Dense vector embeddings (e.g., `all-MiniLM-L6-v2`) combined with sparse keyword matching (BM25) over reciprocal rank fusion (RRF).
- **Cross-Encoder Reranker**: Rescores top candidate chunks to optimize precision at K before context assembly.

### 3.6. Persistence & Asynchronous Processing (`app/database`, `app/cache`, `app/messaging`)
- **PostgreSQL**: Relational schema maintaining user records, conversation histories, full execution state dumps, tool telemetry, and evaluation benchmarks.
- **Redis**: Low-latency caching layer for embedding results, LLM response memoization, rate limit tracking, and distributed lock coordination.
- **RabbitMQ**: AMQP message broker decoupling synchronous user requests from CPU-intensive, long-duration tasks (batch document indexing, deep multi-agent web research, automated regression evaluations).

---

## 4. Failure Domains & Isolation Strategy

1. **LLM Downtime / Rate-Limits**:
   - The LLM Gateway catches connection errors and timeouts.
   - Bounded retries kick in with jittered exponential backoff.
   - If the primary local/cloud model fails, the gateway gracefully falls back to the configured secondary model before raising a controlled `503 Service Unavailable` or returning a degraded response.
2. **Vector Store Failure**:
   - When Qdrant is unreachable, the orchestrator alerts the user, logs a critical error, and gracefully drops back to keyword search or informs the caller that document retrieval is temporarily offline without crashing the worker process.
3. **Agent Infinite Loops**:
   - LangGraph nodes check `iteration_count` against `MAX_AGENT_ITERATIONS`. Exceeding the ceiling triggers an immediate route to the Finalizer agent with an explicit notification of partial completion.
4. **Tool Execution Failures**:
   - Tool exceptions are trapped within the tool execution boundary. Stack traces are never fed directly to the model; structured error messages are returned to the agent state, allowing the agent to self-correct parameters or abandon the tool path.
