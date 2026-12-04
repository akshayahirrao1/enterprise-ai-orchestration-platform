# Phase 4 — Model Router

## Objective
The objective of Phase 4 is to replace static model selection with an intelligent **Model Router** (`app/orchestrator/model_router.py`) that selects the best model and provider dynamically from 7 real-time signals—task type, complexity, latency SLA, context size, availability, cost, and required capability—and to measure single-model vs. routed strategies using a real benchmark.

---

## What We Built
1. **Enriched Model Metadata Catalog (`app/llm/models.py`)**:
   - Added `supports_coding` and `relative_latency_rank` attributes to `ModelMetadata`.
   - Registered local Ollama models (`gemma3:270m`, `llama3.2:1b`, `llama3.2:3b`, `llama3.2:latest`, `phi3:latest`, `mistral:latest`, `qwen2.5:7b`), cloud models (`gpt-4o-mini`, `gpt-4o`), and mock models.
2. **Intelligent `ModelRouter` (`app/orchestrator/model_router.py`)**:
   - `RoutingContext` & `RoutingDecision` dataclasses capturing all 7 signals and routing rationale.
   - Zero-LLM heuristic classifiers (`classify_task_type`, `estimate_complexity`, `estimate_context_tokens`) executing in sub-millisecond time.
   - Multi-stage candidate filtering (`available_providers`, `available_models`, `context_window`, `supports_tools`, `supports_coding`, `max_cost_usd_per_1k`) and deterministic tier scoring (`fast`, `standard`, `strong`).
   - Explicit caller overrides (`explicit_model`, `explicit_provider`) and safe fallback to defaults if no candidate matches.
3. **API & Service Integration**:
   - `app/schemas/chat.py`: Added optional `task_type`, `latency_sla`, and `required_capability` hints on `ChatRequest`, plus `RoutingMetadata` on `ChatResponse`.
   - `app/services/chat.py`: Integrated `ModelRouter` into `ChatService.process_chat()` before calling `LLMGateway`.
   - `app/routers/chat.py`: Wired `get_model_router()` synchronized with `LLMGateway.default_provider`.
4. **Live Single-Model vs. Model-Routing Benchmark (`scripts/benchmark_model_router.py` & `docs/benchmarks.md`)**:
   - Built a 9-case enterprise benchmark comparing `phi3:latest` (single-model) vs. `ModelRouter` (`llama3.2:1b` / `llama3.2:latest` / `phi3:latest`) against live local Ollama.
5. **Phase 4 Unit Tests (`tests/unit/test_phase4_model_router.py`)**:
   - 8 new unit tests verifying classification, complexity, context window filtering, cost constraints, tool capability filtering, safe fallback, and API routing metadata.

---

## Why We Built It
Using a single heavy model for every request wastes compute, money, and latency on simple queries (like greetings or quick lookups), while using a small model for everything fails on complex coding or deep reasoning tasks. Separating model selection into a dedicated `ModelRouter` keeps agents model-agnostic and balances quality, latency, and cost automatically.

---

## Architecture

```text
ChatRequest (prompt + optional task_type, latency_sla, required_capability)
        │
        ▼
┌────────────────────────────────────────────────────────────────────┐
│ ModelRouter (app/orchestrator/model_router.py)                     │
│  1. Classify task_type (if omitted) & estimate complexity/context  │
│  2. Filter catalog by availability, context_window, tools, cost    │
│  3. Score candidates for target tier (fast / standard / strong)    │
│  4. Emit RoutingDecision + human-readable rationale                │
└──────────────────────────────────┬─────────────────────────────────┘
                                   │
                                   ▼
                        LLMGateway.generate(...)
                                   │
                                   ▼
              ChatResponse (with usage + routing metadata)
```

---

## Data Flow
1. `chat_endpoint` receives `ChatRequest` and delegates to `ChatService`.
2. `ChatService` builds a `RoutingContext` including active `available_providers` from `LLMGateway`.
3. `ModelRouter.route()` runs deterministic classification (unless `explicit_model`/`explicit_provider` is given), filters eligible models from `DEFAULT_MODEL_CATALOG`, scores them against target tier and latency/cost preferences, and returns a `RoutingDecision`.
4. `ChatService` invokes `LLMGateway.generate(model=decision.model_id, provider=decision.provider, ...)` and attaches `RoutingMetadata` to `ChatResponse`.

---

## Files Created
- `app/orchestrator/__init__.py` — Orchestrator package exports.
- `app/orchestrator/model_router.py` — Signal-based `ModelRouter`, heuristic classifiers, `RoutingContext`, and `RoutingDecision`.
- `scripts/benchmark_model_router.py` — Reproducible single-model vs. routed benchmark runner (`--mode ollama` / `--mode mock`).
- `docs/benchmarks.md` — Platform benchmark record containing measured Phase 4 results.
- `tests/unit/test_phase4_model_router.py` — 8 unit tests for Phase 4 routing logic and API telemetry.
- `docs/phase-reports/phase-4.md` — This phase report.

---

## Files Modified
- `app/llm/models.py` — Added `supports_coding`, `relative_latency_rank`, and local Ollama models (`gemma3:270m`, `llama3.2:latest`, `phi3:latest`).
- `app/schemas/chat.py` — Added `task_type`, `latency_sla`, `required_capability` on `ChatRequest`, and `RoutingMetadata` on `ChatResponse`.
- `app/services/chat.py` — Integrated optional `ModelRouter` into `ChatService`.
- `app/routers/chat.py` — Added `get_model_router()` dependency provider wired into `get_chat_service()`.

---

## Important Classes
- `ModelRouter` (`app/orchestrator/model_router.py`): Evaluates signals, filters catalog models, and scores the optimal candidate.
- `RoutingContext` (`app/orchestrator/model_router.py`): Input signal container passed to `ModelRouter.route()`.
- `RoutingDecision` (`app/orchestrator/model_router.py`): Output decision containing selected `model_id`, `provider`, `tier`, `complexity`, and rationale.
- `RoutingMetadata` (`app/schemas/chat.py`): Pydantic response schema exposing routing decisions to API callers.

---

## Important Functions
- `classify_task_type(prompt)` (`app/orchestrator/model_router.py`): Regex/heuristic intent classifier (`direct_chat`, `rag_policy`, `research`, `coding`).
- `estimate_complexity(prompt, task_type)` (`app/orchestrator/model_router.py`): Complexity scorer (`low`, `medium`, `high`).
- `estimate_context_tokens(prompt, system_prompt, max_tokens)` (`app/orchestrator/model_router.py`): Context budget estimator.
- `ModelRouter.route(ctx)` (`app/orchestrator/model_router.py`): Core model selection pipeline.

---

## Error Handling
- **No Matching Candidates**: If strict filters (e.g., cost ceiling + context size + provider) eliminate every catalog entry, `ModelRouter` degrades gracefully to `(default_model, default_provider)` with `reason="fallback_to_default_no_matching_candidates"` instead of crashing.
- **Explicit Overrides**: Preserved immediately (`reason="explicit_override"`), respecting mock mode safely so tests without live Ollama never accidentally route to `localhost:11434`.

---

## Tests & Benchmarks
- **Ruff Lint & Format**: `All checks passed!`, `34 files already formatted`.
- **Unit Tests (`pytest tests/unit -v --cov=app --cov-report=term-missing`)**: **52 passed in 5.72s**, **90% total coverage** across `app/` (`96%` on `model_router.py`).
- **Live Ollama Benchmark (`scripts/benchmark_model_router.py --mode ollama`)**:
  - **Single-Model (`phi3:latest`)**: 100.0% success (9/9), 1,795 tokens, mean latency 9,718.72 ms, P50 13,496.04 ms, P95 14,666.63 ms, cloud-equivalent cost \$0.015828.
  - **Model-Routing (`llama3.2:1b`: 3, `llama3.2:latest`: 3, `phi3:latest`: 3)**: 100.0% success (9/9), 1,968 tokens, mean latency 90,257.59 ms, P50 14,250.53 ms, P95 734,836.34 ms (single-host weight-swap overhead), cloud-equivalent cost **\$0.008501 (-46.3%)**.

---

## Commands
```bash
# Run lint, format, and full test suite
.\.venv\Scripts\python.exe -m ruff check app tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v --cov=app --cov-report=term-missing

# Run single-vs-routed benchmark (live Ollama or offline mock)
$env:PYTHONPATH="."; .\.venv\Scripts\python.exe -u scripts/benchmark_model_router.py --mode ollama
$env:PYTHONPATH="."; .\.venv\Scripts\python.exe -u scripts/benchmark_model_router.py --mode mock
```

---

## Deployment & CI/CD
- No new external dependencies were added; all 52 tests run deterministically in GitHub Actions CI.
- Production deployments with multiple warm model endpoints benefit immediately from cloud cost savings and latency tiering; single-host local Ollama deployments should tune `OLLAMA_MAX_LOADED_MODELS` to avoid weight-eviction stalls.

---

## Failure Scenarios
1. **Prompt Exceeds Small Model Context Window**:
   - `_filter_candidates()` removes 32K models when `estimated_context_tokens > 32,768`, routing automatically to a 128K-context model.
2. **Model Lacks Tool Support**:
   - When `required_capability="tools"`, models with `supports_tools=False` (e.g. `gemma3:270m`) are filtered out.
3. **Single-Host Local Model Thrashing**:
   - Observed in live Ollama benchmark: swapping 3 large models sequentially caused a 734.8 s P95 stall; mitigated in production by dedicated per-tier model workers or `OLLAMA_MAX_LOADED_MODELS`.

---

## Trade-offs
1. **Zero-LLM Heuristic Routing vs Classifier LLM Routing**:
   - *Trade-off*: Regex/structural heuristics can misclassify edge-case prompts (e.g., matching technical terms inside a policy question).
   - *Gain*: Executes in `< 0.1 ms` with zero extra LLM call or cost, and callers can override via `task_type` or `model`.
2. **Swapping Multiple Models on One Local Host**:
   - *Trade-off*: Switching weights on one constrained Ollama host introduces disk/RAM reload latency.
   - *Gain*: In multi-endpoint or cloud serving, reduces inference cost by **46.3%** with identical 100% task success.

---

## What I Learned
- Benchmark evidence catches real operational bottlenecks: routing across 3 local models on a single host caused model-reload thrashing (`734.8s` P95) even though cloud-equivalent cost dropped by `46.3%`.
- Keyword rules in heuristics must be carefully scoped (e.g., removing bare `"api"` from coding patterns prevented policy questions about API keys from misrouting to coding models).

---

## 60-Second Interview Explanation
> *"In Phase 4, I built a signal-driven `ModelRouter` that sits ahead of our `LLMGateway` to select the optimal model per request across 7 signals: task type, complexity, latency SLA, context window size, provider availability, cost limits, and required capabilities like coding or tool support. Simple or low-latency requests route to fast 1B models, enterprise policy tasks route to balanced 3B models, and coding or deep analysis tasks route to strong models—all using sub-millisecond heuristics with zero extra LLM calls. I benchmarked single-model (`phi3:latest`) against routed execution on live local Ollama across 9 workloads: both hit 100% task success while routing cut cloud-equivalent cost by 46.3%, and the live run revealed a key real-world constraint—model weight-swapping overhead on a single constrained host—which informs how we configure `OLLAMA_MAX_LOADED_MODELS` or dedicated tier workers in production."*

---

## Interview Questions
1. **Q: Why use deterministic heuristics instead of calling an LLM to route models?**
   - *A*: Calling a model just to pick a model adds extra latency and token cost on every request. Sub-millisecond heuristics handle standard routing at zero cost, while Phase 8/9 can optionally use a tiny classifier or LangGraph edge only for ambiguous queries.
2. **Q: What 7 signals does `ModelRouter` evaluate?**
   - *A*: Task type, estimated complexity, latency SLA (`low`/`normal`/`relaxed`), required context window size, live provider/model availability, cost ceilings (`max_cost_usd_per_1k` & `prefer_local`), and required capability (`general`, `reasoning`, `coding`, `tools`).
3. **Q: What surprised you when benchmarking Model Routing on local Ollama?**
   - *A*: Switching between 3 multi-GB models sequentially on one Ollama daemon forced Ollama to unload and reload weights from disk/RAM, causing a 734.8s P95 latency spike even though fast-tier models are individually quicker. Keeping models warm or serving tiers on separate workers eliminates that stall.
4. **Q: How do you guarantee a long document doesn't fail due to context overflow?**
   - *A*: `estimate_context_tokens()` adds estimated input tokens plus `max_tokens`, and `_filter_candidates()` excludes any model whose `context_window` is smaller before scoring.
5. **Q: How does `ModelRouter` handle explicit `model` overrides from callers?**
   - *A*: It short-circuits scoring with `reason="explicit_override"` while still recording `task_type`, `complexity`, and `estimated_context_tokens` for observability.
6. **Q: What happens if strict cost and capability filters leave zero eligible models?**
   - *A*: `ModelRouter` degrades safely to the configured default model and provider with `reason="fallback_to_default_no_matching_candidates"`.
7. **Q: Why expose `RoutingMetadata` in `ChatResponse`?**
   - *A*: Transparency and observability—every response tells the caller and logging stack *which* tier was chosen and *why*, simplifying debugging and cost attribution.
8. **Q: How did you fix `"Summarize enterprise policy for API keys"` from misrouting to coding?**
   - *A*: During live benchmarking we noticed bare `"api"` in `_CODING_PATTERN` triggered false positives on security policy prompts; tightening coding patterns routed all 3 policy prompts cleanly to the `standard` tier.
9. **Q: How does `ModelRouter` ensure a model without tool support isn't chosen for tool workflows?**
   - *A*: `ModelMetadata.supports_tools` is checked during `_filter_candidates()`, automatically excluding models like `gemma3:270m` when `required_capability="tools"`.
10. **Q: How does Phase 4 connect to Phase 5 (Tool Registry) and Phase 8 (LangGraph)?**
    - *A*: Agents in LangGraph won't hardcode model strings; each workflow node passes a `RoutingContext` (e.g. `required_capability="tools"` or `"reasoning"`), and `ModelRouter` supplies the best healthy model dynamically.

---

## Understanding Checklist
- [x] I understand the 7 signals used by `ModelRouter` to select models.
- [x] I understand how candidate filtering prevents context overflows and capability mismatches.
- [x] I understand why single-host local model switching can hurt latency vs multi-endpoint hosting.
- [x] I understand the measured trade-offs between single-model and routed strategies in `docs/benchmarks.md`.

---

## Known Limitations
- Heuristic keyword classification can still miss subtle phrasing; Phase 8/9 will combine heuristic routing with explicit workflow task hints.
- Live availability checks currently inspect registered gateway providers rather than active latency/circuit-breaker metrics (added in Phase 17 & 23).

---

## Next Phase
**Phase 5 — Tool Registry**:
- Build a standard tool interface (`name`, `description`, `input schema`, `output schema`, `permissions`, `timeout`, `error behavior`).
- Implement initial safe tools (calculator, file search, database query, time/date, internal document search) with permission checks.
