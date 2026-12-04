# Phase 9 — Multi-Agent System

## Objective
The objective of Phase 9 is to design and implement a disciplined **Multi-Agent System** (`app/agents/`) composed of five specialized agents — **Research Agent**, **Retrieval Agent**, **Analysis Agent**, **Critic Agent**, and **Finalizer Agent** — where every agent explicitly declares its **responsibility**, **typed input/output schemas**, **tool whitelist**, **RBAC role permissions**, and **failure behavior**, all coordinated via LangGraph (`MultiAgentOrchestrator`).

---

## What We Built
1. **Standardized Agent Contract (`app/agents/base.py`, `app/schemas/agents.py`)**:
   - Defined `AgentSpec`, `FailureBehavior` (`"degrade" | "raise"`), `AgentPermissionError` (HTTP `403`), and `BaseAgent` ABC with `check_role_permission()`, `check_tool_permission()`, `append_trace()`, and `spec()`.
2. **Five Specialized Enterprise Agents (`app/agents/`)**:
   - `ResearchAgent` (`app/agents/research.py`): Decomposes multi-part queries into focused `sub_questions` via `ModelRouter` + `LLMGateway` (degrading cleanly to heuristic splitting if LLM generation fails).
   - `RetrievalAgent` (`app/agents/retrieval.py`): Executes tenant- and RBAC-filtered `HybridRetriever` + `LexicalCrossReranker` searches across all `sub_questions`, deduplicating chunks by `chunk_id`.
   - `AnalysisAgent` (`app/agents/analysis.py`): Whitelists `calculator`, `time_date`, and `database_query`, enforces both `check_tool_permission()` and `ToolRegistry.execute()` RBAC, synthesizes a cited draft via `ModelRouter` + `LLMGateway`, and safely abstains if neither documents nor successful tool results exist.
   - `CriticAgent` (`app/agents/critic.py`): Audits draft answers for lexical groundedness against retrieved evidence and tool outputs, enforces `groundedness_threshold=0.75`, validates safe abstentions, and triggers bounded retries on `FAIL`.
   - `FinalizerAgent` (`app/agents/finalizer.py`): Attaches provenance `citations` and `verified=True` when the critic passes cleanly, or replaces unverified/errored drafts with a safe refusal notice (`verified=False`, empty citations).
3. **Multi-Agent LangGraph Coordinator (`app/workflows/multi_agent.py`)**:
   - `MultiAgentOrchestrator` compiles a 5-node `StateGraph(WorkflowState)` with `MemorySaver` checkpointing:
     `START -> research_agent -> retrieval_agent -> analysis_agent -> critic_agent -> (retry: retrieval_agent | finalizer: finalizer_agent) -> END`.
   - Exposes `list_agent_specs()`, `draw_mermaid()`, and `async def run(...)`.
4. **API Schemas & Router (`app/schemas/agents.py`, `app/routers/agents.py`)**:
   - `GET /api/v1/agents`: Returns all 5 `AgentSpec` contracts (`input_schema`, `output_schema`, `allowed_tools`, `allowed_roles`, `failure_behavior`).
   - `GET /api/v1/agents/graph`: Exports the compiled multi-agent LangGraph topology in Mermaid syntax.
   - `POST /api/v1/agents/run`: Runs the full 5-agent pipeline with RBAC headers (`X-User-Role`, `X-User-ID`, `X-Request-ID`) and bounded retries.
5. **Phase 9 Tests (`tests/unit/test_phase9_agents.py`)**:
   - 5 comprehensive tests covering explicit agent contracts, tool whitelist + role RBAC denials, end-to-end RAG + calculator tool synthesis, bounded retry recovery vs exhausted safe refusal, and `/api/v1/agents*` endpoints.

---

## Why We Built It
Monolithic prompts struggle when a single LLM call has to decompose ambiguous questions, search multiple sub-topics, run privileged tools, synthesize cited answers, and audit itself for hallucinations. Splitting these responsibilities into five focused agents with machine-readable I/O contracts, strict least-privilege tool whitelists, and an independent Critic/Finalizer gate prevents privilege escalation and ensures unverified answers never reach end users.

---

## Architecture

```text
START
  │
  ▼
[ research_agent ]  ──► decomposes task into sub_questions (heuristic fallback on failure)
  │
  ▼
[ retrieval_agent ] ◄──(retry on critic FAIL & retrieval_runs <= max_retries)
  │   (HybridRetriever + LexicalCrossReranker, tenant + RBAC filtered, dedup by chunk_id)
  ▼
[ analysis_agent ]  ──► executes whitelisted tools (RBAC via ToolRegistry) & synthesizes draft
  │
  ▼
[ critic_agent ]    ──► evaluates groundedness score >= 0.75 vs evidence & tool outputs
  │
  ├──(PASS / errors / retries exhausted)──► [ finalizer_agent ] ──► END
```

---

## Data Flow
1. `POST /api/v1/agents/run` initializes `WorkflowState` with caller identity (`user_id`, `role`, `tenant_id`, `request_id`) and invokes `MultiAgentOrchestrator.run()`.
2. `ResearchAgent` writes `sub_questions` and `search_plan` into `state["metadata"]`.
3. `RetrievalAgent` queries `HybridRetriever` across `sub_questions` with tenant/role filters, reranks hits, deduplicates by `chunk_id`, and stores top snippets in `state["retrieved_documents"]`.
4. `AnalysisAgent` inspects the task for supported tool invocations (`calculator`, `time_date`, `database_query`), checks its agent whitelist (`check_tool_permission`) and caller RBAC (`ToolRegistry.execute`), and synthesizes `state["answer"]`.
5. `CriticAgent` computes groundedness over retrieved evidence + successful tool outputs, updating `state["critic_result"]` and incrementing `retry_count` if `FAIL` and `retry_count < max_retries`.
6. `_route_after_critic()` checks `executed_nodes.count("retrieval_agent") <= max_retries` to either retry retrieval or transition to `FinalizerAgent`, which emits verified cited answers or safe refusals.

---

## Files Created
- `app/agents/__init__.py` — Exports `BaseAgent`, `AgentSpec`, `AgentPermissionError`, `FailureBehavior`, and all 5 agents.
- `app/agents/base.py` — `BaseAgent` ABC and `AgentPermissionError`.
- `app/agents/research.py` — `ResearchInput`, `ResearchOutput`, `ResearchAgent`.
- `app/agents/retrieval.py` — `RetrievalInput`, `RetrievalOutput`, `RetrievalAgent`.
- `app/agents/analysis.py` — `AnalysisInput`, `AnalysisOutput`, `AnalysisAgent`.
- `app/agents/critic.py` — `CriticInput`, `CriticOutput`, `CriticAgent`.
- `app/agents/finalizer.py` — `FinalizerInput`, `FinalizerOutput`, `FinalizerAgent`.
- `app/workflows/multi_agent.py` — `MultiAgentOrchestrator` compiled LangGraph coordinator.
- `app/schemas/agents.py` — `AgentSpec`, `FailureBehavior`, `AgentListResponse`, `MultiAgentRunRequest`, `MultiAgentRunResponse`, `AgentGraphResponse`.
- `app/routers/agents.py` — `/api/v1/agents`, `/api/v1/agents/graph`, `/api/v1/agents/run`.
- `tests/unit/test_phase9_agents.py` — 5 unit and API tests for Phase 9.
- `docs/phase-reports/phase-9.md` — This phase report.

---

## Files Modified
- `app/schemas/__init__.py` — Re-exported Phase 9 agent schemas.
- `app/routers/__init__.py` — Re-exported `agents_router`.
- `app/main.py` — Mounted `agents_router`.

---

## Important Classes
- `BaseAgent` (`app/agents/base.py`): Enforces standardized contract attributes (`responsibility`, `input_schema`, `output_schema`, `allowed_tools`, `allowed_roles`, `failure_behavior`), role checks, tool whitelist checks, and execution trace helpers.
- `ResearchAgent`, `RetrievalAgent`, `AnalysisAgent`, `CriticAgent`, `FinalizerAgent` (`app/agents/*.py`): Five single-purpose agents cooperating over shared `WorkflowState`.
- `MultiAgentOrchestrator` (`app/workflows/multi_agent.py`): Compiles and executes the 5-agent LangGraph `StateGraph`.

---

## Important Functions
- `BaseAgent.spec()` (`app/agents/base.py`): Exports JSON schemas, allowed tools, allowed roles, and failure mode for `/api/v1/agents`.
- `BaseAgent.check_tool_permission()` & `BaseAgent.check_role_permission()` (`app/agents/base.py`): Raises `AgentPermissionError` (`403`) on unauthorized tools or roles.
- `MultiAgentOrchestrator._route_after_critic()` (`app/workflows/multi_agent.py`): Bounded loop controller gating retry vs `finalizer_agent`.

---

## Error Handling
- **Role / Whitelist Violation**: Calling `check_role_permission` or `check_tool_permission` with an unauthorized role or unwhitelisted tool raises `AgentPermissionError` (HTTP `403`).
- **RBAC Tool Denial Inside Graph**: Caught inside `AnalysisAgent._maybe_run_tool()`, recorded in `errors` and `tool_results`, flagged as `FAIL` by `CriticAgent`, and turned into a safe refusal (`verified=False`) by `FinalizerAgent`.
- **LLM Decomposition Failure (`ResearchAgent`)**: Degrades gracefully via `_heuristic_decompose()` instead of aborting the pipeline.

---

## Tests
- **Ruff Lint & Format**: `All checks passed!`, `83 files already formatted`.
- **Unit & Integration Tests (`.\.venv\Scripts\python.exe -m pytest tests/unit -v`)**: **81 passed in 5.91s** (all 5 new Phase 9 tests in `tests/unit/test_phase9_agents.py` plus all 76 existing Phase 0–8 tests pass).

---

## Commands
```bash
# Lint, format check, and unit tests
.\.venv\Scripts\python.exe -m ruff check app evaluation tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app evaluation tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v
```

---

## Deployment & CI/CD
- No new third-party dependencies were required beyond `langgraph` and `langchain-core` added in Phase 8.
- Avoided circular imports between `app/agents/`, `app/schemas/`, `app/workflows/`, and `app/routers/` by placing `AgentSpec` and `FailureBehavior` DTOs inside `app/schemas/agents.py` (dependency-free).

---

## Failure Scenarios
1. **Unwhitelisted Tool Access (`web_search` on `AnalysisAgent`)**:
   - Rejected immediately by `check_tool_permission()` with `AgentPermissionError` (`403`).
2. **Low-Privilege Role Requesting SQL (`READ_ONLY` calling `database_query`)**:
   - Blocked by `ToolRegistry`, recorded in `errors`, rejected by `CriticAgent`, and finalized with `"Request could not be completed safely..."` and `verified=False`.
3. **Exhausted Retries on Persistent Hallucination**:
   - `_route_after_critic()` stops at `max_retries` (`retrieval_agent` runs `1 + max_retries` times) and routes to `FinalizerAgent`, returning a groundedness refusal with `citations=[]`.

---

## Trade-offs
1. **Separate `MultiAgentOrchestrator` Graph vs Merging Into Phase 8 `WorkflowEngine`**:
   - *Trade-off*: Two LangGraph endpoints (`/api/v1/workflows/*` and `/api/v1/agents/*`).
   - *Gain*: Preserves Phase 8 cleanly while demonstrating both single-agent routed workflows and strict 5-agent specialized pipelines side by side.
2. **Co-locating `AgentSpec` in `app/schemas/agents.py`**:
   - *Trade-off*: `app/agents/base.py` imports `AgentSpec` from `app/schemas/agents.py`.
   - *Gain*: Clean unidirectional dependency DAG with zero circular imports across routers, schemas, workflows, and agents.

---

## What I Learned
- How splitting planning (`ResearchAgent`), evidence gathering (`RetrievalAgent`), execution (`AnalysisAgent`), verification (`CriticAgent`), and output formatting (`FinalizerAgent`) isolates failure modes and security boundaries.
- Why Pydantic DTOs (`AgentSpec`) belong in `app/schemas/` so API schemas never import runtime agent/workflow modules in a cycle.
- Why tracking `executed_nodes.count("retrieval_agent") <= max_retries` prevents off-by-one retry loops when `CriticAgent` caps `retry_count`.

---

## 60-Second Interview Explanation
> *"In Phase 9, I upgraded our orchestration layer into a 5-agent LangGraph system: Research, Retrieval, Analysis, Critic, and Finalizer. Every agent inherits from a `BaseAgent` contract defining its exact responsibility, Pydantic input/output schemas, allowed tools, RBAC roles, and failure behavior—and all five contracts are inspectable via `GET /api/v1/agents`. On a request, Research decomposes complex queries into sub-questions, Retrieval executes tenant- and RBAC-filtered hybrid search across those sub-questions, Analysis runs strictly whitelisted tools (`calculator`, `time_date`, `database_query`) through `ToolRegistry` and drafts a cited answer, Critic audits groundedness and can trigger a bounded retry back to Retrieval, and Finalizer either attaches provenance citations or issues a safe refusal if verification fails."*

---

## Interview Questions
1. **Q: Why separate CriticAgent and FinalizerAgent instead of having one node validate and return?**
   - *A*: `CriticAgent` evaluates groundedness and controls graph routing (retry vs finish), whereas `FinalizerAgent` owns output formatting, citation projection, and safe-refusal fallbacks regardless of how upstream nodes exited.
2. **Q: How are permissions enforced across agents and tools?**
   - *A*: Defense-in-depth at two layers: each agent enforces its own caller RBAC (`check_role_permission`) and least-privilege tool whitelist (`check_tool_permission`), and `ToolRegistry.execute()` independently enforces caller RBAC + argument sandboxing.
3. **Q: What happens if the LLM fails during query decomposition in `ResearchAgent`?**
   - *A*: Because `ResearchAgent.failure_behavior` is `"degrade"`, it catches the failure and degrades to deterministic regex/punctuation sub-question splitting so downstream retrieval still executes.
4. **Q: How do you guarantee `FinalizerAgent` never ships hallucinated claims?**
   - *A*: `FinalizerAgent` sets `verified = (critic_result["verdict"] == "PASS") and not errors`. Whenever `verified` is `False`, it clears `citations` and substitutes a standard safe refusal message.
