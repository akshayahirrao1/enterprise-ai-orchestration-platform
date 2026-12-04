# Phase 8 — LangGraph Workflow Engine

## Objective
The objective of Phase 8 is to introduce an explicit, stateful **LangGraph Workflow Engine** (`app/workflows/`) with a minimal typed `WorkflowState` schema and cyclical state transitions (`START -> classify_task -> select_workflow -> execute_* -> critic -> END`), uniting our `ModelRouter`, `LLMGateway`, `ToolRegistry`, and `HybridRetriever` inside one inspectable execution graph.

---

## What We Built
1. **Explicit `WorkflowState` Schema (`app/workflows/state.py`)**:
   - Minimal, JSON-serializable `TypedDict` tracking `request_id`, `user_id`, `role`, `tenant_id`, `task`, `task_type`, `selected_workflow`, `selected_model`, `selected_provider`, `messages`, `retrieved_documents`, `tool_results`, `answer`, `critic_result`, `retry_count`, `max_retries`, `errors`, and `metadata`.
2. **Compiled LangGraph `StateGraph` (`app/workflows/engine.py`)**:
   - `WorkflowEngine` compiling nodes and conditional edges with `MemorySaver` thread-scoped checkpointing (`thread_id=request_id`):
     - `classify_task`: Classifies task intent and calls `ModelRouter.route()` to select model/provider.
     - `select_workflow`: Selects route (`direct_chat`, `rag_policy`, `tool_assisted`).
     - `execute_direct`, `execute_rag`, `execute_tools`: Execute the chosen path while enforcing RBAC (`ToolRegistry` + `HybridRetriever` payload filters).
     - `critic`: Scores groundedness/completeness and triggers bounded retries (`retry_count < max_retries`) or transitions to `END`.
   - `draw_mermaid()` exports the compiled graph topology in Mermaid diagram syntax.
3. **API Endpoints & Schemas (`app/schemas/workflows.py`, `app/routers/workflows.py`)**:
   - `POST /api/v1/workflows/run`: Executes the LangGraph state machine and returns the full execution trace (`executed_nodes`, `critic_result`, `tool_results`, `retrieved_documents`, `retry_count`, `duration_ms`).
   - `GET /api/v1/workflows/graph`: Returns the Mermaid topology diagram.
4. **Packaging Update (`pyproject.toml`)**:
   - Promoted `langgraph>=0.2.35` and `langchain-core>=0.3.10` to core dependencies so CI and Docker images include the workflow engine automatically.
   - Configured `addopts = "-p no:langsmith"` under `[tool.pytest.ini_options]` to prevent Windows App Control plugin-loading conflicts during offline test runs.
5. **Phase 8 Unit & Integration Tests (`tests/unit/test_phase8_langgraph.py`)**:
   - 5 tests verifying direct/tool paths, in-graph RBAC enforcement, grounded critic PASS, bounded retry recovery, infinite-loop termination at `max_retries`, and API endpoints.

---

## Why We Built It
Before Phase 8, Chat, Tools, and RAG operated as separate, linear endpoints. Real enterprise tasks need conditional routing, shared state between steps, bounded backtracking when a critic flags an ungrounded draft, and step-by-step execution traces. LangGraph provides cyclical state graphs, typed state reducers, and checkpointing without ad-hoc recursion.

---

## Architecture

```text
START
  │
  ▼
[ classify_task ] ──► ModelRouter selects model & provider
  │
  ▼
[ select_workflow ]
  │
  ├──(direct_chat)───► [ execute_direct ] ─┐
  ├──(rag_policy)────► [ execute_rag ] ◄───┼───(retry if FAIL & retry_count < max_retries)
  └──(tool_assisted)─► [ execute_tools ] ──┤
                                           ▼
                                      [ critic ] ──► (PASS or max_retries reached) ──► END
```

---

## Data Flow
1. `POST /api/v1/workflows/run` builds `initial_state` and calls `engine.run(...)` with `thread_id=request_id`.
2. `classify_task` classifies `task` and invokes `ModelRouter.route()`.
3. `select_workflow` chooses `direct_chat`, `rag_policy`, or `tool_assisted`; the conditional edge routes only to the selected execution node.
4. The execution node invokes `LLMGateway`, `HybridRetriever` + `LexicalCrossReranker`, or `ToolRegistry` (enforcing RBAC!).
5. `critic` evaluates output quality (`_compute_groundedness` for RAG, error/non-empty checks for direct/tools). If `FAIL` on RAG with `retry_count < max_retries`, it increments `retry_count` and loops back to `execute_rag`; otherwise it transitions to `END`.

---

## Files Created
- `app/workflows/__init__.py` — Exports `WorkflowEngine`, `WorkflowRoute`, `WorkflowState`.
- `app/workflows/state.py` — Explicit `WorkflowState` `TypedDict` schema.
- `app/workflows/engine.py` — `WorkflowEngine` nodes, conditional edges, `MemorySaver` checkpointing, and `draw_mermaid()`.
- `app/schemas/workflows.py` — `WorkflowRunRequest`, `WorkflowRunResponse`, `WorkflowGraphResponse`.
- `app/routers/workflows.py` — `/api/v1/workflows/run` and `/api/v1/workflows/graph`.
- `tests/unit/test_phase8_langgraph.py` — 5 unit & API tests for Phase 8.
- `docs/phase-reports/phase-8.md` — This phase report.

---

## Files Modified
- `pyproject.toml` — Added `langgraph` & `langchain-core` to core `dependencies` and `addopts = "-p no:langsmith"` to pytest config.
- `app/routers/__init__.py` & `app/schemas/__init__.py` — Exported workflow router and schemas.
- `app/main.py` — Mounted `workflows_router`.

---

## Important Classes
- `WorkflowState` (`app/workflows/state.py`): Typed graph state passed between nodes.
- `WorkflowEngine` (`app/workflows/engine.py`): Builds, compiles, visualizes, and executes the LangGraph `StateGraph`.

---

## Important Functions
- `WorkflowEngine._build_graph()` (`app/workflows/engine.py`): Wires nodes, conditional edges, and `MemorySaver`.
- `WorkflowEngine._critic_node()` & `_critic_edge()` (`app/workflows/engine.py`): Evaluates groundedness and controls bounded retries.
- `WorkflowEngine.draw_mermaid()` (`app/workflows/engine.py`): Generates Mermaid flowchart from the compiled graph.

---

## Error Handling
- **Tool RBAC Denial / Runtime Error**: Caught inside `_execute_tools_node`, recorded in `state["errors"]` and `tool_results`, and flagged as `FAIL` by `_critic_node` without crashing the ASGI worker.
- **Infinite Loop Prevention**: `_critic_edge` checks both `retry_count <= max_retries` and `rag_runs <= max_retries` in `executed_nodes`, guaranteeing bounded termination.

---

## Tests
- **Ruff Lint & Format**: `All checks passed!`, `72 files already formatted`.
- **Unit & Integration Tests (`pytest tests/unit -v`)**: **76 passed in 5.70s** (`88%` total coverage across `app/`, `92%` on `app/workflows/engine.py`, `100%` on `app/routers/workflows.py`).

---

## Commands
```bash
# Run lint, format, and full test suite
.\.venv\Scripts\python.exe -m ruff check app evaluation tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app evaluation tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v
```

---

## Deployment & CI/CD
- `langgraph` and `langchain-core` are now core dependencies in `pyproject.toml`, ensuring both GitHub Actions CI and `Dockerfile` builds install them cleanly.

---

## Failure Scenarios
1. **Hallucinated RAG Draft**:
   - Caught by `_critic_node()` (`score < 0.75`); increments `retry_count` and loops back to `execute_rag`.
2. **Repeated Failures Exhausting `max_retries`**:
   - Terminates cleanly at `max_retries` (`rag_executions == 1 + max_retries`) without infinite recursion.
3. **Unauthorized Tool Request (`USER` requesting SQL)**:
   - Blocked by `ToolRegistry` inside `_execute_tools_node`; `critic_result` reports `FAIL` with authorization error details.

---

## Trade-offs
1. **`MemorySaver` Checkpointer in Phase 8 vs PostgreSQL Checkpointer**:
   - *Trade-off*: In-memory thread checkpoints do not survive container restarts.
   - *Gain*: Zero database setup needed in Phase 8 while keeping LangGraph's checkpointer interface ready for PostgreSQL persistence in Phase 14.
2. **Self-Contained `_compute_groundedness` in `app/workflows/engine.py` vs Importing `evaluation/`**:
   - *Trade-off*: Small groundedness helper lives in `app/`.
   - *Gain*: Keeps runtime Docker images completely decoupled from `evaluation/` (which `.dockerignore` excludes).

---

## What I Learned
- Why keeping `WorkflowState` minimal and JSON-serializable enables clean checkpointing and debugging.
- How LangGraph conditional edges decouple node logic from graph routing (`_route_workflow_edge`, `_critic_edge`).
- Why `app/` must never import from `evaluation/` when `.dockerignore` excludes `evaluation/` from production containers.

---

## 60-Second Interview Explanation
> *"In Phase 8, I integrated LangGraph to orchestrate our platform as an explicit, inspectable state machine. I defined a minimal typed `WorkflowState` holding correlation IDs, task classification, selected model, retrieved documents, tool outputs, critic verdicts, and retry counts. The compiled `StateGraph` routes every request from `START -> classify_task -> select_workflow`, then uses conditional edges to dispatch to `execute_direct`, `execute_rag` (hybrid search + reranking), or `execute_tools` (RBAC-enforced `ToolRegistry`), all converging on a `critic` node. If a RAG draft scores below our `0.75` groundedness threshold, a bounded conditional edge loops back up to `max_retries` times before exiting cleanly—and the API even exposes `/api/v1/workflows/graph` to render the live Mermaid topology."*

---

## Interview Questions
1. **Q: Why use LangGraph instead of a simple `if/else` chain in `ChatService`?**
   - *A*: `if/else` chains are linear; LangGraph supports cyclical edges (for bounded critic retries), typed state reducers, `MemorySaver`/PostgreSQL checkpointing, and built-in Mermaid topology inspection.
2. **Q: How do you prevent infinite retry loops in your LangGraph workflow?**
   - *A*: Both `_critic_node` and `_critic_edge` enforce `retry_count < max_retries` and verify the count of `execute_rag` runs in `executed_nodes`, guaranteeing bounded termination.
3. **Q: What is the benefit of `MemorySaver` in `StateGraph.compile(checkpointer=...)`?**
   - *A*: Checkpoints state per `thread_id` (`request_id`), establishing the exact hook needed for pause/resume, human-in-the-loop approvals, and PostgreSQL persistence in Phase 14.
4. **Q: How does LangGraph enforce tool RBAC?**
   - *A*: `_execute_tools_node` builds a `ToolContext(user_id, role, request_id)` from the authenticated request headers and delegates execution to `ToolRegistry.execute()`, which blocks unauthorized roles in backend Python.
5. **Q: Why keep `WorkflowState` minimal?**
   - *A*: Bloated state objects with non-serializable objects (like database connections or clients) break LangGraph checkpointing and complicate debugging.

---

## Understanding Checklist
- [x] I understand `WorkflowState` and why state fields are typed and JSON-serializable.
- [x] I understand how `StateGraph` wires nodes and conditional edges (`_route_workflow_edge`, `_critic_edge`).
- [x] I understand how bounded retries prevent infinite loops.
- [x] I understand why `app/` stays independent of `evaluation/` for Docker runtime builds.

---

## Known Limitations
- Execution nodes currently run single-step logic; **Phase 9** decomposes them into dedicated collaborating agents (Research, Retrieval, Analysis, Critic, Finalizer).
- Self-healing currently re-runs retrieval on the same query; **Phase 10** adds intelligent query reformulation and insufficient-evidence replacement.

---

## Next Phase
**Phase 9 — Multi-Agent System**:
- Introduce specialized, collaborating agents inside the workflow: **Research Agent**, **Retrieval Agent**, **Analysis Agent**, **Critic Agent**, and **Finalizer Agent**, each with explicit responsibility, input/output contracts, tools, permissions, and failure behavior.
