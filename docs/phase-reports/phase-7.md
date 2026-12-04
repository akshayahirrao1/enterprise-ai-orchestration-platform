# Phase 7 — RAG Evaluation

## Objective
The objective of Phase 7 is to build an automated, repeatable **RAG Evaluation Subsystem** (`evaluation/`) that measures both **Retrieval** (`Recall@K`, `MRR`, `nDCG@K`) and **Generation** (`groundedness`, `answer_relevance`, `citation_correctness`) against a ground-truth enterprise QA dataset, establishing real quantitative baselines before introducing LangGraph and self-healing loops.

---

## What We Built
1. **Evaluation Corpus & Ground-Truth QA Dataset (`evaluation/datasets/`)**:
   - `enterprise_corpus.json`: 5 multi-section enterprise documents (HR Parental Leave 2026, Security Governance, Platform SLA, Data Stores Architecture, Hybrid RAG Guide).
   - `enterprise_rag_eval.json`: 12 QA items containing `question`, `expected_answer`, `expected_sources`, and `evidence_keywords`.
2. **Retrieval Metrics (`evaluation/metrics/retrieval_metrics.py`)**:
   - `deduplicate_sources()`: Preserves first-appearance rank per source document.
   - `recall_at_k()`, `reciprocal_rank()` (for MRR), `ndcg_at_k()`, and `aggregate_retrieval_metrics()`.
3. **Generation Metrics (`evaluation/metrics/generation_metrics.py`)**:
   - `groundedness_score()`: Measures sentence-level factual support against retrieved evidence chunks.
   - `answer_relevance_score()`: Scores evidence keyword coverage, expected answer overlap, and question alignment.
   - `citation_correctness_score()`: Evaluates inline `[1]`, `[2]` precision and source provenance recall.
4. **Automated Judges (`evaluation/judges/groundedness_judge.py`)**:
   - `BaseJudge` interface with `DeterministicHeuristicJudge` (fast, zero-cost CI gate) and `LLMJudge` (LLM-as-a-judge via `LLMGateway` with deterministic fallback).
5. **Evaluation Runner (`evaluation/runners/rag_eval_runner.py`)**:
   - Ingests the corpus, runs retrieval ablations (`dense_only`, `sparse_bm25`, `hybrid_no_rerank`, `hybrid_plus_rerank`), runs end-to-end RAG queries, and outputs JSON summaries + latency statistics.
6. **Phase 7 Unit Tests (`tests/unit/test_phase7_evaluation.py`)**:
   - 5 unit tests verifying dataset integrity, mathematical metric accuracy, judge verdicts, and runner execution.

---

## Why We Built It
Without automated evaluation metrics, RAG tuning is guesswork: changing chunk sizes, switching embedders, or modifying prompts can silently break answer quality or citation accuracy. Establishing real quantitative baselines in Phase 7 gives us:
- **Retrieval vs Generation isolation**: When an answer fails, we immediately know whether the retriever missed the document (`Recall@K` / `MRR`) or the LLM hallucinated/mis-cited (`groundedness` / `citation_correctness`).
- **Evidence-driven targets for Self-Healing (Phase 10)**: Our live Ollama baseline surfaced 2 failing questions (`eval-08` and `eval-11`) at `83.3%` pass rate—giving Phase 10 a measurable baseline to improve upon.

---

## Architecture

```text
enterprise_corpus.json ──► RAGService.ingest()
enterprise_rag_eval.json ──► rag_eval_runner.py
                                │
        ┌───────────────────────┴───────────────────────┐
        ▼                                               ▼
Retrieval Ablations                            End-to-End Evaluation
(dense / sparse / hybrid / rerank)             (RAGService.query -> Answer + Citations)
        │                                               │
        ▼                                               ▼
Recall@3, Recall@5, MRR, nDCG@5                BaseJudge (Heuristic or LLMJudge)
                                                ├─ groundedness_score
                                                ├─ answer_relevance_score
                                                └─ citation_correctness_score
```

---

## Data Flow
1. `rag_eval_runner.py` loads `enterprise_corpus.json` and ingests it into `RAGService` (15 chunks).
2. `evaluate_retrieval_mode()` tests `dense`, `sparse`, `hybrid` (no rerank), and `hybrid + rerank` on all 12 questions, measuring `Recall@3`, `Recall@5`, `MRR`, and `nDCG@5`.
3. `evaluate_end_to_end()` runs `RAGService.query()` per question, passes the returned answer, citations, and retrieved snippets to `DeterministicHeuristicJudge`, and aggregates generation quality + latency metrics.

---

## Files Created
- `evaluation/__init__.py` — Evaluation package marker.
- `evaluation/datasets/enterprise_corpus.json` — 5 enterprise reference documents.
- `evaluation/datasets/enterprise_rag_eval.json` — 12 ground-truth QA items.
- `evaluation/metrics/__init__.py` — Metrics exports.
- `evaluation/metrics/retrieval_metrics.py` — `recall_at_k`, `reciprocal_rank`, `ndcg_at_k`, `aggregate_retrieval_metrics`.
- `evaluation/metrics/generation_metrics.py` — `groundedness_score`, `answer_relevance_score`, `citation_correctness_score`.
- `evaluation/judges/__init__.py` — Judge exports.
- `evaluation/judges/groundedness_judge.py` — `BaseJudge`, `DeterministicHeuristicJudge`, `LLMJudge`.
- `evaluation/runners/__init__.py` — Runner package marker.
- `evaluation/runners/rag_eval_runner.py` — Automated retrieval & end-to-end RAG evaluation CLI/runner.
- `tests/unit/test_phase7_evaluation.py` — 5 unit tests for Phase 7 metrics, judges, and runner.
- `docs/phase-reports/phase-7.md` — This phase report.

---

## Files Modified
- `docs/benchmarks.md` — Recorded live Phase 7 RAG retrieval ablation and `llama3.2:latest` generation baseline results.

---

## Important Classes
- `BaseJudge`, `DeterministicHeuristicJudge`, `LLMJudge` (`evaluation/judges/groundedness_judge.py`): Evaluation judge abstractions producing structured `JudgeVerdict` results.
- `JudgeVerdict` (`evaluation/judges/groundedness_judge.py`): Contains `groundedness`, `answer_relevance`, `citation_correctness`, `passed`, and `reason`.

---

## Important Functions
- `recall_at_k()`, `reciprocal_rank()`, `ndcg_at_k()` (`evaluation/metrics/retrieval_metrics.py`): Standard IR ranking and coverage metrics.
- `groundedness_score()`, `answer_relevance_score()`, `citation_correctness_score()` (`evaluation/metrics/generation_metrics.py`): Generation quality metrics.
- `run_baseline_evaluation()` (`evaluation/runners/rag_eval_runner.py`): Orchestrates corpus ingestion, retrieval ablations, and end-to-end scoring.

---

## Error Handling
- **Zero/Empty Inputs**: Metric functions safely return `0.0` (or `1.0` when both expected and retrieved are empty) without `ZeroDivisionError`.
- **LLM Judge Malformed Output**: `LLMJudge` wraps JSON extraction in a `try/except` and automatically falls back to `DeterministicHeuristicJudge` if the judge LLM outputs invalid JSON.

---

## Tests & Measured Baselines
- **Ruff Lint & Format**: `All checks passed!`, `66 files already formatted`.
- **Pytest + Coverage**: `71 passed in 6.01s`, **87% total coverage** across `app/`.
- **Live Ollama Baseline (`--llm ollama --model llama3.2:latest`, 12 questions, 15 chunks)**:
  - **Retrieval (`hybrid_plus_rerank`)**: `Recall@3 = 1.0`, `Recall@5 = 1.0`, `MRR = 1.0`, `nDCG@5 = 1.0`.
  - **Generation (`llama3.2:latest`)**: `Mean Groundedness = 0.9329`, `Mean Answer Relevance = 0.8399`, `Mean Citation Correctness = 0.8500`, `Pass Rate = 83.3% (10/12)`.
  - **Latency**: Mean `5,742.64 ms`, P95 `6,673.91 ms`.

---

## Commands
```bash
# Run lint, format, and unit test suite
.\.venv\Scripts\python.exe -m ruff check app evaluation tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app evaluation tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v --cov=app --cov-report=term-missing

# Run RAG evaluation baseline (offline mock vs live Ollama)
$env:PYTHONPATH="."; .\.venv\Scripts\python.exe -m evaluation.runners.rag_eval_runner --llm mock
$env:PYTHONPATH="."; .\.venv\Scripts\python.exe -u -m evaluation.runners.rag_eval_runner --llm ollama --model llama3.2:latest
```

---

## Deployment & CI/CD
- Deterministic unit tests (`tests/unit/test_phase7_evaluation.py`) and mock-mode evaluation runner checks execute in `< 1s` inside GitHub Actions CI with zero external model calls.
- Live Ollama / LLMJudge evaluations run on-demand or in scheduled evaluation workflows.

---

## Failure Scenarios
1. **Model Paraphrases or Omits Key Phrases (`eval-08`, `eval-11`)**:
   - Surfaced cleanly by the baseline run (`0.7143` and `0.5000` groundedness) rather than hidden—demonstrating why Phase 10's critic + self-healing loop is needed.
2. **Invalid Citation Index (`[99]`)**:
   - Penalized automatically by `citation_correctness_score()` because `99` is absent from `citations`.

---

## Trade-offs
1. **Deterministic Heuristic Judge vs Always-On LLM Judge**:
   - *Trade-off*: Token-overlap heuristics can slightly under-score valid synonyms or over-score overlapping boilerplate (caught in unit testing!).
   - *Gain*: Runs in milliseconds for \$0.00 in CI, while `LLMJudge` remains available when semantic judging is desired.
2. **15-Chunk Focused Enterprise Corpus for Phase 7 Baseline**:
   - *Trade-off*: Small focused corpus yields `1.0` retrieval recall across all modes; larger noisy corpora in Phase 18 will separate `hybrid + rerank` from `dense_only`.
   - *Gain*: Establishes clean, verified end-to-end baseline numbers for generation (`83.3%` pass rate) before Phase 8–10 upgrades.

---

## What I Learned
- How `Recall@K`, `MRR`, and `nDCG@K` measure distinct aspects of retrieval (coverage vs rank of first hit vs graded position quality over unique sources).
- Why real evaluation runs catch concrete failure cases (`eval-08` and `eval-11`) that unit tests alone miss.
- Why keeping deterministic CI evaluators alongside optional `LLMJudge` evaluators keeps CI fast and free while supporting deep semantic evaluation.

---

## 60-Second Interview Explanation
> *"In Phase 7, I built a dedicated RAG Evaluation subsystem under `evaluation/` to replace guesswork with real baselines. I created a 12-question enterprise ground-truth dataset and implemented retrieval metrics (`Recall@K`, `MRR`, `nDCG@K`) and generation metrics (`groundedness`, `answer_relevance`, `citation_correctness`), backed by both a deterministic heuristic judge for fast zero-cost CI gates and an `LLMJudge` with JSON parsing and safe fallback. Running our evaluation runner against live local Ollama (`llama3.2:latest`) established our baseline: `1.0` Recall@5 and MRR on retrieval, `0.9329` mean groundedness, `0.8500` citation correctness, and an `83.3%` (10/12) pass rate—explicitly surfacing two failure cases that motivate our Phase 10 self-healing RAG loop."*

---

## Interview Questions
1. **Q: What is the difference between Recall@K, MRR, and nDCG?**
   - *A*: `Recall@K` asks *"Are the right documents anywhere in the top K?"*; `MRR` asks *"How high up is the FIRST right document?"*; `nDCG@K` rewards placing ALL relevant documents as close to rank #1 as possible with logarithmic position discounting.
2. **Q: Why deduplicate source document IDs before computing Recall@K and nDCG?**
   - *A*: Multiple chunks from the same document shouldn't inflate Recall@K above 1.0 or double-count relevance in DCG; deduplicating by first appearance evaluates document-level ranking fairly.
3. **Q: Why separate Retrieval evaluation from Generation evaluation?**
   - *A*: If a user gets a wrong answer, you need to diagnose *where* it broke: low `Recall@K` means fix chunking/embeddings/search, while high `Recall@K` with low `groundedness` means fix prompt instructions, context formatting, or add a Critic loop.
4. **Q: How does `citation_correctness_score()` work?**
   - *A*: It parses inline `[1]`, `[2]` tags from the answer, checks whether every referenced index actually exists in returned `citations` and points to `expected_sources` (precision), combined with source coverage (recall).
5. **Q: Why build both `DeterministicHeuristicJudge` and `LLMJudge`?**
   - *A*: Running an LLM judge on every pull request in CI is slow and costly. `DeterministicHeuristicJudge` runs in milliseconds at zero cost in CI, while `LLMJudge` is used for deeper semantic grading.
6. **Q: How does `LLMJudge` handle malformed JSON from a local model?**
   - *A*: It extracts JSON via regex, clamps scores to `[0.0, 1.0]`, and falls back automatically to `DeterministicHeuristicJudge` if parsing fails.
7. **Q: What did your real Ollama Phase 7 baseline reveal?**
   - *A*: Retrieval hit `1.0` across all metrics, while `llama3.2:latest` achieved `0.9329` mean groundedness, `0.85` citation correctness, and `83.3%` pass rate (`10/12`), exposing 2 lower-scoring cases (`eval-08`, `eval-11`) to target in Phase 10.
8. **Q: Why did you keep `evaluation/` separate from `app/`?**
   - *A*: Evaluation datasets, runners, and judges are offline/dev verification tooling and shouldn't bloat the production runtime container (`.dockerignore` excludes `evaluation/`).
9. **Q: What happens if a model cites a source not in `expected_sources`?**
   - *A*: `citation_correctness_score()` drops immediately because inline precision checks `cited_by_id[num].source in expected_set`.
10. **Q: How does Phase 7 feed into Phase 8 (LangGraph) and Phase 10 (Self-Healing RAG)?**
    - *A*: The `groundedness_score` and `JudgeVerdict.passed` threshold (`0.75`) become the exact Critic decision signal inside the LangGraph self-healing retry edge, and we can re-run `rag_eval_runner.py` in Phase 10 to prove improvement over the `83.3%` baseline!

---

## Understanding Checklist
- [x] I understand how Recall@K, MRR, and nDCG@K measure retrieval quality.
- [x] I understand how groundedness, answer relevance, and citation correctness measure generation quality.
- [x] I understand why both deterministic CI judges and LLM judges are valuable.
- [x] I understand the real baseline numbers recorded in `docs/benchmarks.md`.

---

## Known Limitations
- Current dataset has 12 questions across 5 documents; larger adversarial and multi-hop datasets will be added in Phase 18 (Evaluation Platform).
- No automatic retry loop exists yet when groundedness < 0.75 (coming in Phase 8–10).

---

## Next Phase
**Phase 8 — LangGraph Workflow Engine**:
- Introduce explicit, typed `WorkflowState` and cyclical graph transitions (`START -> classify_task -> select_workflow -> execute_workflow -> critic -> END`) powered by LangGraph.
