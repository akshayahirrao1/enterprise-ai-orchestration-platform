# Phase 5 — Tool Registry

## Objective
The objective of Phase 5 is to build a secure, extensible **Tool Registry** (`app/tools/`) with a standardized tool contract, backend-enforced RBAC permissions, typed Pydantic input/output validation, bounded timeout isolation, and 5 initial enterprise tools (`calculator`, `time_date`, `file_search`, `internal_doc_search`, `database_query`) exposed through `/api/v1/tools`.

---

## What We Built
1. **Standard Tool Contract (`app/tools/base.py`)**:
   - `BaseTool`: Abstract base class requiring every tool to declare `name`, `description`, `input_schema`, `output_schema`, `allowed_roles`, `timeout_seconds`, and `error_behavior` (`"raise"` vs `"return_error"`).
   - `ToolContext`: Immutable caller identity (`user_id`, `role`, `request_id`).
   - `ToolDefinitionSchema` & `ToolExecutionResult`: Standardized JSON schemas for discovery and execution envelopes.
2. **Central `ToolRegistry` (`app/tools/registry.py`)**:
   - Enforces the 5-step execution pipeline: `Tool Selection -> Permission Check -> Input Validation -> Bounded Execution (asyncio.wait_for) -> Output Validation`.
   - Role-filtered `list_tools(role=...)` hides unauthorized tools from callers and agents.
3. **5 Initial Safe Enterprise Tools (`app/tools/builtin/`)**:
   - `CalculatorTool` (`calculator.py`): AST-based safe arithmetic evaluator (no `eval()`/`exec()`, exponent cap, division-by-zero protection).
   - `TimeDateTool` (`time_date.py`): Supports `UTC`, `UTC±HH:MM` offsets, and IANA `ZoneInfo` timezones.
   - `FileSearchTool` (`file_search.py`): Sandboxed file/content search rejecting `../` path traversal via `Path.resolve().is_relative_to(root_dir)`.
   - `InternalDocSearchTool` (`doc_search.py`): Keyword overlap search across markdown enterprise documentation (precursor to Phase 6 Hybrid RAG).
   - `DatabaseQueryTool` (`database_query.py`): Restricted to `ADMIN` and `ENGINEER` roles; runs read-only `SELECT` queries against an isolated SQLite sample database protected by SQL keyword validation and a `sqlite3` read-only authorizer.
4. **Domain Exceptions & API Layer**:
   - `app/exceptions/handlers.py`: Added `ToolNotFoundError` (404), `ToolPermissionError` (403), `ToolValidationError` (400), `ToolTimeoutError` (504), and `ToolExecutionError` (500).
   - `app/schemas/tools.py` & `app/routers/tools.py`: Added `GET /api/v1/tools` and `POST /api/v1/tools/{tool_name}/execute`, mounted in `app/main.py`.
5. **Phase 5 Unit & Security Tests (`tests/unit/test_phase5_tools.py`)**:
   - 9 tests covering RBAC filtering, code-injection prevention, path traversal blocking, SQL injection blocking, timeout error behaviors, validation errors, and HTTP API endpoints.

---

## Why We Built It
LLMs cannot run code, read databases, or check live time by themselves—and letting an LLM trigger arbitrary backend functions without strict guardrails is a critical security risk. A central `ToolRegistry` ensures:
- **Security is enforced in Python backend code**, never delegated to the LLM.
- **Inputs and outputs are strictly typed**, preventing malformed parameters from crashing tools.
- **Runaway tools are stopped by timeouts**, returning structured errors an agent can understand and recover from.

---

## Architecture

```text
Caller / Agent (X-User-Role, X-User-ID, X-Request-ID)
         │
         ▼
FastAPI Router (app/routers/tools.py)
         │
         ▼
┌────────────────────────────────────────────────────────────────────┐
│ ToolRegistry (app/tools/registry.py)                               │
│  1. Tool Selection   ──► Lookup by name (404 if missing)           │
│  2. Permission Check ──► role in tool.allowed_roles (403 if denied)│
│  3. Input Validation ──► tool.input_schema.model_validate (400)    │
│  4. Timeout Sandbox  ──► asyncio.wait_for(..., timeout_seconds)    │
│  5. Output Envelope  ──► ToolExecutionResult (success/error/ms)    │
└──────────────────────────────────┬─────────────────────────────────┘
                                   │
       ┌──────────────┬────────────┼────────────┬──────────────┐
       ▼              ▼            ▼            ▼              ▼
  calculator      time_date   file_search   doc_search   database_query
  (AST math)     (UTC/IANA)   (Path-locked) (Markdown)  (ADMIN/ENGINEER)
```

---

## Data Flow
1. Caller requests `GET /api/v1/tools` with `X-User-Role: USER` -> receives schemas for 4 allowed tools (`database_query` is hidden).
2. Caller submits `POST /api/v1/tools/calculator/execute` with `{"arguments": {"expression": "25 * 4"}}`.
3. `ToolRegistry.execute()` validates `USER` permission, validates `CalculatorInput`, runs AST evaluation under `timeout_seconds=2.0`, validates `CalculatorOutput`, and returns `ToolExecutionResult(success=True, output={"expression": "25 * 4", "result": 100.0}, ...)`.
4. If `USER` attempts `POST /api/v1/tools/database_query/execute`, `ToolRegistry` immediately raises `ToolPermissionError` -> HTTP `403 Forbidden`.

---

## Files Created
- `app/tools/__init__.py` — Exports and `create_default_tool_registry()` / `get_tool_registry()` factory.
- `app/tools/base.py` — `BaseTool`, `ToolContext`, `ToolDefinitionSchema`, `ToolExecutionResult`, `Role`, `ErrorBehavior`.
- `app/tools/registry.py` — Central `ToolRegistry` implementation.
- `app/tools/builtin/__init__.py` — Built-in tools package exports.
- `app/tools/builtin/calculator.py` — Safe AST-based `CalculatorTool`.
- `app/tools/builtin/time_date.py` — `TimeDateTool` supporting UTC, offsets, and IANA zones.
- `app/tools/builtin/file_search.py` — Path-traversal-safe `FileSearchTool`.
- `app/tools/builtin/doc_search.py` — Keyword-scored `InternalDocSearchTool`.
- `app/tools/builtin/database_query.py` — Read-only RBAC-restricted `DatabaseQueryTool`.
- `app/schemas/tools.py` — `ToolListResponse` and `ToolExecuteRequest`.
- `app/routers/tools.py` — FastAPI router for `/api/v1/tools`.
- `tests/unit/test_phase5_tools.py` — 9 unit and security tests for Phase 5.
- `docs/phase-reports/phase-5.md` — This phase report.

---

## Files Modified
- `app/exceptions/handlers.py` — Added `ToolNotFoundError`, `ToolPermissionError`, `ToolValidationError`, `ToolTimeoutError`, `ToolExecutionError`.
- `app/exceptions/__init__.py` — Exported the new tool exceptions.
- `app/routers/__init__.py` — Exported `tools_router`.
- `app/schemas/__init__.py` — Exported `ToolExecuteRequest` and `ToolListResponse`.
- `app/main.py` — Mounted `tools_router` on the FastAPI application.

---

## Important Classes
- `BaseTool` (`app/tools/base.py`): Standard contract implemented by all tools.
- `ToolRegistry` (`app/tools/registry.py`): Executes the selection -> permission -> validation -> timeout -> result pipeline.
- `ToolContext` (`app/tools/base.py`): Carries caller `user_id`, `role`, and `request_id`.
- `CalculatorTool`, `TimeDateTool`, `FileSearchTool`, `InternalDocSearchTool`, `DatabaseQueryTool` (`app/tools/builtin/`): The 5 initial enterprise tools.

---

## Important Functions
- `ToolRegistry.execute()` (`app/tools/registry.py`): Core tool orchestration and sandboxing method.
- `ToolRegistry.list_tools(role)` (`app/tools/registry.py`): Filters tool schemas by caller role.
- `_eval_ast_node()` (`app/tools/builtin/calculator.py`): Safe recursive AST evaluator avoiding `eval()`.
- `FileSearchTool._resolve_safe_dir()` (`app/tools/builtin/file_search.py`): Prevents directory escape attacks.
- `_read_only_authorizer()` (`app/tools/builtin/database_query.py`): SQLite C-level authorizer permitting only read operations.

---

## Error Handling
- **Unknown Tool**: Raises `ToolNotFoundError` (HTTP `404`).
- **Unauthorized Role**: Always raises `ToolPermissionError` (HTTP `403`), regardless of `error_behavior`.
- **Invalid Arguments**: Raises `ToolValidationError` (HTTP `400`).
- **Timeouts & Runtime Errors**: Controlled per tool by `error_behavior`:
  - `"return_error"` (default for agent-facing tools): Returns `ToolExecutionResult(success=False, error=...)` so an agent can observe the mistake and self-correct.
  - `"raise"`: Raises `ToolTimeoutError` (HTTP `504`) or `ToolExecutionError` (HTTP `500`).

---

## Tests
- **Ruff Lint & Format**: `All checks passed!`, `46 files already formatted`.
- **Unit & Security Tests (`pytest tests/unit -v --cov=app --cov-report=term-missing`)**: **61 passed in 8.75s**, **92% total coverage** across `app/`.

---

## Commands
```bash
# Run lint, format, and full test suite
.\.venv\Scripts\python.exe -m ruff check app tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v --cov=app --cov-report=term-missing
```

---

## Deployment & CI/CD
- Uses only Python standard library (`ast`, `sqlite3`, `zoneinfo`, `pathlib`, `asyncio`) plus existing FastAPI/Pydantic dependencies—zero new external packages needed.
- All 61 tests run automatically in GitHub Actions CI.

---

## Failure Scenarios
1. **Prompt Injection Attempting Code Execution in Calculator**:
   - `"__import__('os').system('echo pwn')"` is rejected by AST inspection (`ast.Call` only allows whitelisted math functions).
2. **Path Traversal in File Search**:
   - `subdirectory=".."` fails `candidate.is_relative_to(self.root_dir)` and is blocked.
3. **Privilege Escalation on Database Tool**:
   - `USER` or `READ_ONLY` calling `database_query` is blocked with HTTP `403 Forbidden`.
4. **SQL Injection (`DROP TABLE` / stacked `; DELETE`)**:
   - Blocked by SQL validator AND SQLite `_read_only_authorizer`.
5. **Slow / Hanging Tool**:
   - Cancelled cleanly by `asyncio.wait_for(..., timeout=tool.timeout_seconds)`.

---

## Trade-offs
1. **In-Memory Seeded SQLite for Phase 5 `DatabaseQueryTool` vs Full PostgreSQL**:
   - *Trade-off*: Uses sample in-memory tables until Phase 14 (PostgreSQL).
   - *Gain*: Keeps Phase 5 self-contained, zero-infrastructure, and 100% testable in CI while establishing real RBAC + read-only authorizer boundaries.
2. **AST Math Parser vs SymPy/numexpr**:
   - *Trade-off*: Supports standard arithmetic and basic math functions rather than symbolic calculus.
   - *Gain*: Zero external dependencies and strict control over allowed AST nodes and exponent DoS bounds.

---

## What I Learned
- Why backend RBAC checks must happen *before* tool execution and never rely on LLM prompt instructions.
- How `error_behavior="return_error"` lets agents read structured error messages (e.g., `"Division by zero is not allowed"`) and fix their own parameters instead of crashing the entire workflow.
- Why supporting explicit `UTC±HH:MM` offsets alongside `ZoneInfo` prevents platform-specific timezone database failures on Windows hosts lacking `tzdata`.

---

## 60-Second Interview Explanation
> *"In Phase 5, I built a standardized, security-first `ToolRegistry` along with 5 enterprise tools: an AST-based safe calculator, UTC/IANA time lookup, path-sandboxed file search, internal markdown doc search, and a read-only SQL database query tool. Every tool declares typed Pydantic input/output schemas, allowed RBAC roles, a strict execution timeout, and explicit error behavior (`return_error` vs `raise`). When executed, `ToolRegistry` enforces a 5-step pipeline—selection, backend RBAC permission check, schema validation, `asyncio.wait_for` timeout sandboxing, and output validation. Permissions are enforced strictly in backend Python code so a prompt-injected LLM can never trick a `USER` session into accessing `ENGINEER`/`ADMIN` database tools, and every tool guards against domain-specific attacks like `eval()` code injection, `../` path traversal, and SQL mutations."*

---

## Interview Questions
1. **Q: How does your system stop an LLM from running an unauthorized tool via prompt injection?**
   - *A*: Authorization is enforced strictly in backend Python inside `ToolRegistry.check_permission()` using the authenticated caller's `ToolContext.role`, completely independent of LLM output. Additionally, `list_tools(role)` hides unauthorized tool schemas from the model in the first place.
2. **Q: Why does `CalculatorTool` use Python's `ast` module instead of `eval()`?**
   - *A*: `eval()` executes arbitrary Python bytecode (allowing `__import__('os').system(...)` RCE). Walking the AST restricts evaluation strictly to numeric literals, arithmetic operators, and whitelisted math functions, plus caps exponent sizes to prevent CPU DoS.
3. **Q: Why support both `return_error` and `raise` for tool `error_behavior`?**
   - *A*: During autonomous agent loops, a transient tool error (like bad SQL syntax or division by zero) should be returned cleanly as `ToolExecutionResult(success=False, error=...)` so the agent can self-correct. Security violations (`ToolPermissionError`) always raise immediately.
4. **Q: How does `FileSearchTool` prevent `../../etc/passwd` directory traversal?**
   - *A*: It resolves the requested directory with `Path.resolve()` and asserts `candidate.is_relative_to(self.root_dir)` before opening any file.
5. **Q: How does `DatabaseQueryTool` enforce read-only access?**
   - *A*: Three layers: RBAC (`ADMIN`/`ENGINEER` only), SQL validation rejecting non-`SELECT`/stacked/mutating keywords, and SQLite's C-level `set_authorizer()` denying everything except `SELECT`, `READ`, and `FUNCTION` actions.
6. **Q: Why enforce `timeout_seconds` per tool?**
   - *A*: A slow database query or large directory scan should never hang an async FastAPI worker indefinitely. `asyncio.wait_for()` bounds execution per tool.
7. **Q: How does `ToolRegistry` connect to Phase 4 (`ModelRouter`) and Phase 8 (`LangGraph`)?**
   - *A*: `ModelRouter` already filters out models with `supports_tools=False` when `required_capability="tools"`, and LangGraph tool nodes will invoke `ToolRegistry.execute()` directly using the workflow state's caller context.
8. **Q: Why validate tool outputs with `output_schema` in addition to inputs?**
   - *A*: Guarantees downstream agents and API callers receive predictable, typed JSON contracts and catches unexpected internal tool bugs before corrupt data enters workflow state.
9. **Q: How do you test tool timeouts cleanly in unit tests?**
   - *A*: Inject a lightweight async `_SlowTool` with `timeout_seconds=0.05` sleeping for `0.2s`, testing both `return_error` and `raise` modes in 50ms.
10. **Q: What happens when `X-User-Role` contains an invalid role string on `/api/v1/tools`?**
    - *A*: FastAPI validates the header against `Role = Literal["ADMIN", "ENGINEER", "USER", "READ_ONLY"]` and rejects unrecognized roles automatically with HTTP `422`.

---

## Understanding Checklist
- [x] I understand the 5-step ToolRegistry execution pipeline.
- [x] I understand why RBAC permissions are enforced in backend Python rather than prompts.
- [x] I understand how AST math parsing, `is_relative_to()`, and SQLite `set_authorizer()` sandbox each tool.
- [x] I understand how `timeout_seconds` and `error_behavior` isolate failures.

---

## Known Limitations
- Caller role is currently read from `X-User-Role` header for Phase 5 demonstration; cryptographic JWT/API-key role extraction arrives in Phase 12 (Policy Engine & Guardrails).
- `DatabaseQueryTool` queries an isolated sample SQLite database until Phase 14 (PostgreSQL).

---

## Next Phase
**Phase 6 — Complete RAG Subsystem**:
- Build document ingestion, parsing, cleaning, chunking, metadata preservation, embeddings, Qdrant vector storage, hybrid dense + sparse BM25 retrieval, reranking, context construction, and citation-grounded generation.
