# Data Flow & Workflow State Architecture

## 1. Introduction

This document details the exact sequence of events, data transformations, and state schemas utilized within the **Enterprise AI Orchestration Platform**. It covers synchronous request-response lifecycles, self-healing cycles, asynchronous job distribution, and distributed telemetry propagation.

---

## 2. Synchronous Policy / RAG Query Lifecycle

Below is the step-by-step sequence diagram illustrating an enterprise user submitting a question that requires policy verification and knowledge retrieval:

```
User               FastAPI Ingress         Task Router         Retriever          LLM Gateway         Critic Agent       Client
 |                       |                      |                   |                  |                   |                |
 |--- POST /chat ------->|                      |                   |                  |                   |                |
 |    (Query + Headers)  |                      |                   |                  |                   |                |
 |                       |-- 1. Auth & Rate --->|                   |                  |                   |                |
 |                       |      Check (Redis)   |                   |                  |                   |                |
 |                       |-- 2. Validate Req -->|                   |                  |                   |                |
 |                       |      (Pydantic)      |                   |                  |                   |                |
 |                       |                      |                   |                  |                   |                |
 |                       |-- 3. Init State ---->|                   |                  |                   |                |
 |                       |                      |-- 4. Route Task ->|                  |                   |                |
 |                       |                      |   [Policy/RAG]    |                  |                   |                |
 |                       |                      |                   |                  |                   |                |
 |                       |                      |------------------>|-- 5. Embed Query |                   |                |
 |                       |                      |                   |-- 6. Hybrid Srch |                   |                |
 |                       |                      |                   |-- 7. Rerank Top-K|                   |                |
 |                       |                      |<-- Return Chunks -|                  |                   |                |
 |                       |                      |                                      |                   |                |
 |                       |                      |-- 8. Assemble Prompt with Citations->|                   |                |
 |                       |                      |                                      |-- 9. Infer Model -|                |
 |                       |                      |<-- Draft Response with Citations ----|                   |                |
 |                       |                      |                                                          |                |
 |                       |                      |-- 10. Evaluate Groundedness & Claim Alignment ---------->|                |
 |                       |                      |                                                          |-- 11. Verify   |
 |                       |                      |<-- Evaluation Result: PASS (Score: 0.92) ----------------|                |
 |                       |                      |                                                                           |
 |                       |<-- Final Response ---|                                                                           |
 |                       |    (JSON + Citations)|                                                                           |
 |<-- 200 OK + Payload --|                      |                                                                           |
```

### Step Breakdown:
1. **Request Ingestion**: Caller sends `POST /api/v1/chat` with authorization header and user query.
2. **Context Injection**: Middleware assigns a unique UUID `request_id` and attaches it to request context, logging headers, and OpenTelemetry spans.
3. **Guardrail Screening**: Ingress policy checks for prompt injection patterns and verifies caller token budget.
4. **State Initialization**: Workflow engine creates initial `WorkflowState` object containing query, metadata, and empty tool/retrieval records.
5. **Task Classification**: Router executes fast classification (using rule heuristic or fast LLM) and designates the execution graph (e.g., `RAG_WORKFLOW`).
6. **Retrieval**: Retrieval Agent computes embedding vectors, executes dense cosine similarity in Qdrant and sparse BM25 lookup, and applies reciprocal rank fusion (RRF).
7. **Reranking**: Candidate chunks are scored using a cross-encoder model to retain only the top 3-5 most pertinent fragments.
8. **Generation**: Synthesis node prompts LLM with strict context constraints, demanding numbered citations matching chunk identifiers.
9. **Critic Evaluation**: Critic Agent scans draft output against source chunks to compute Faithfulness and Groundedness scores.
10. **State Finalization**: Finalizer formats JSON response, records audit log into PostgreSQL, stores cache in Redis, and emits Prometheus metrics.

---

## 3. Self-Healing RAG Recovery Loop

When generated content fails grounding checks, the system does not crash or output hallucinations. Instead, it enters a bounded self-healing cycle:

```
[Generation Completed]
          |
          v
[Critic Evaluates Groundedness]
          |
   Score < Threshold?
    /           \
  (No)          (Yes)
   v              v
[PASS]      Retry Count < MAX_RETRIES?
   |            /           \
   |          (Yes)         (No)
   |           v              v
   |     [Reformulate    [Safe Degradation:
   |      Query Node]     Return explicit
   |           |          "Insufficient Evidence"
   |           v          notification]
   |     [Retrieve with       |
   |      New Terms]          |
   |           |              |
   |           v              |
   |     [Regenerate]         |
   |           |              |
   +-----------+--------------+
               |
               v
     [Return Final Response]
```

### Self-Healing Guardrails:
- **Maximum Retries**: Bounded strictly to `2` (configurable via `SELF_HEALING_MAX_RETRIES`).
- **No Loop Amplification**: If query reformulation fails to retrieve new evidence, the loop terminates immediately.
- **Fail-Safe Response**: The user receives: *"The requested policy cannot be substantiated with verified enterprise documentation."* instead of an ungrounded hallucination.

---

## 4. Asynchronous Background Task Architecture (RabbitMQ)

For long-running computational workloads (multi-document corpus ingestion, multi-source competitive research, and automated benchmark evaluations):

```
Client              FastAPI API              RabbitMQ Queue              Async Worker              PostgreSQL / Redis
  |                      |                          |                          |                          |
  |-- POST /async-job -->|                          |                          |                          |
  |                      |-- 1. Create Job Rec ---->|                          |                          |-- Store Status:
  |                      |      (Status: PENDING)   |                          |                          |   "PENDING"
  |                      |-- 2. Publish Message --->|                          |                          |
  |<-- 202 Accepted -----|                          |                          |                          |
  |    (Job ID returned) |                          |                          |                          |
  |                      |                          |-- 3. Consume Message --->|                          |
  |                      |                          |      (Ack when done)     |-- 4. Execute Multi-Step -|
  |                      |                          |                          |      Agent Workflow      |
  |                      |                          |                          |-- 5. Update Progress --->|-- Cache Progress
  |                      |                          |                          |-- 6. Persist Result ---->|-- Store Status:
  |                      |                          |                          |                          |   "COMPLETED"
  |-- GET /jobs/{id} --->|                          |                          |                          |
  |<-- 200 (Completed)---|--------------------------|--------------------------|------------------------->|-- Read from DB
```

---

## 5. Workflow State Schema (LangGraph)

The internal graph state must remain serializable, immutable per transition, and strictly typed. Below is the reference `WorkflowState` structure:

```python
class WorkflowState(TypedDict):
    # Tracing & Identification
    request_id: str
    user_id: str
    tenant_id: str
    
    # Input & Output
    user_query: str
    final_response: Optional[str]
    
    # Task Routing
    task_type: Literal["direct_chat", "rag_policy", "multi_agent_research", "code_investigation"]
    selected_model: str
    
    # Execution Context
    retrieved_documents: list[dict]       # chunk_id, content, score, metadata
    tool_calls: list[dict]                # tool_name, parameters, result, latency
    agent_scratchpad: list[str]           # Internal thought chain / planning notes
    
    # Evaluation & Self-Healing
    critic_verdict: Optional[Literal["PASS", "FAIL"]]
    groundedness_score: float
    retry_count: int
    error_log: list[str]
    
    # Timings & Audit
    created_at: datetime
    execution_duration_ms: float
```
