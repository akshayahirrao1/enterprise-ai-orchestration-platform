"""
Unit tests for Phase 7 RAG Evaluation: dataset integrity, Retrieval metrics
(Recall@K, MRR, nDCG@K), Generation metrics (groundedness, relevance, citation correctness),
judges, and evaluation runner.
"""

import math
from pathlib import Path

import pytest

from app.llm.base import LLMResult
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.schemas.rag import Citation
from evaluation.judges.groundedness_judge import DeterministicHeuristicJudge, LLMJudge
from evaluation.metrics.generation_metrics import (
    answer_relevance_score,
    citation_correctness_score,
    groundedness_score,
)
from evaluation.metrics.retrieval_metrics import (
    aggregate_retrieval_metrics,
    deduplicate_sources,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)
from evaluation.runners.rag_eval_runner import load_json_dataset, run_baseline_evaluation

DATASETS_DIR = Path(__file__).resolve().parent.parent.parent / "evaluation" / "datasets"


def test_eval_dataset_schema_and_completeness():
    """Verify corpus and QA evaluation dataset exist with required fields."""
    corpus = load_json_dataset(DATASETS_DIR / "enterprise_corpus.json")
    qa = load_json_dataset(DATASETS_DIR / "enterprise_rag_eval.json")

    assert len(corpus) >= 5
    assert len(qa) >= 10
    corpus_sources = {d["source"] for d in corpus}

    for item in qa:
        assert "question" in item and item["question"]
        assert "expected_answer" in item and item["expected_answer"]
        assert "expected_sources" in item and item["expected_sources"]
        assert "evidence_keywords" in item and item["evidence_keywords"]
        for src in item["expected_sources"]:
            assert src in corpus_sources


def test_retrieval_metrics_recall_mrr_ndcg():
    """Verify exact mathematical correctness of Recall@K, MRR, and nDCG@K."""
    # Deduplication preserves first rank
    assert deduplicate_sources(["a.md", "b.md", "a.md", "c.md"]) == ["a.md", "b.md", "c.md"]

    # Expected at rank 2
    retrieved = ["noise.md", "target.md", "target.md", "other.md"]
    expected = ["target.md"]
    assert recall_at_k(retrieved, expected, k=1) == 0.0
    assert recall_at_k(retrieved, expected, k=2) == 1.0
    assert reciprocal_rank(retrieved, expected) == 0.5
    assert ndcg_at_k(retrieved, expected, k=3) == pytest.approx(1.0 / math.log2(3), rel=1e-4)

    # Aggregation
    agg = aggregate_retrieval_metrics(
        [
            {"recall_at_3": 1.0, "recall_at_5": 1.0, "reciprocal_rank": 1.0, "ndcg_at_5": 1.0},
            {"recall_at_3": 0.0, "recall_at_5": 1.0, "reciprocal_rank": 0.25, "ndcg_at_5": 0.4},
        ]
    )
    assert agg["recall_at_3"] == 0.5
    assert agg["recall_at_5"] == 1.0
    assert agg["mrr"] == 0.625


def test_generation_metrics_and_citation_correctness():
    """Verify groundedness, answer relevance, and citation correctness scoring."""
    evidence = ["Eligible employees receive 16 weeks of 100% paid maternity leave."]
    good_answer = "Employees receive 16 weeks of paid maternity leave [1]."
    hallucinated_answer = "Staff qualify for unlimited free flights and rocket stipends [1]."

    g_good = groundedness_score(good_answer, evidence)
    g_bad = groundedness_score(hallucinated_answer, evidence)
    assert g_good >= 0.9
    assert g_bad < 0.2

    r_good = answer_relevance_score(
        question="How many weeks of paid maternity leave?",
        answer=good_answer,
        expected_answer="Employees get 16 weeks paid maternity leave.",
        evidence_keywords=["16", "weeks", "maternity"],
    )
    assert r_good >= 0.85

    citations = [
        Citation(
            citation_id=1,
            chunk_id="hr::0",
            doc_id="hr",
            source="policies/hr.md",
            title="HR",
            section="Leave",
            snippet=evidence[0],
            score=0.95,
        )
    ]
    c_match = citation_correctness_score(good_answer, citations, ["policies/hr.md"])
    c_wrong = citation_correctness_score(good_answer, citations, ["other/doc.md"])
    assert c_match == 1.0
    assert c_wrong == 0.0


@pytest.mark.asyncio
async def test_deterministic_and_llm_judges():
    """Verify DeterministicHeuristicJudge and LLMJudge JSON parsing + fallback."""
    citations = [
        Citation(
            citation_id=1,
            chunk_id="c1",
            doc_id="d1",
            source="sla.md",
            title="SLA",
            section="Uptime",
            snippet="The API guarantees 99.9% monthly uptime.",
            score=0.9,
        )
    ]
    det_judge = DeterministicHeuristicJudge(pass_threshold=0.75)
    verdict = await det_judge.evaluate(
        question="What is the uptime SLA?",
        answer="The API guarantees 99.9% monthly uptime [1].",
        expected_answer="99.9% monthly uptime.",
        expected_sources=["sla.md"],
        evidence_keywords=["99.9%", "uptime"],
        evidence_texts=["The API guarantees 99.9% monthly uptime."],
        citations=citations,
    )
    assert verdict.passed is True
    assert verdict.groundedness >= 0.75
    assert verdict.citation_correctness == 1.0

    class _JudgeMockClient(MockLLMClient):
        async def generate(self, prompt: str, **kwargs) -> LLMResult:
            return LLMResult(
                content='{"groundedness": 0.95, "answer_relevance": 0.92, "reason": "Verified"}',
                model="judge-model",
                provider="mock",
                prompt_tokens=20,
                completion_tokens=15,
                duration_ms=1.0,
            )

    gateway = LLMGateway(
        providers={"mock": _JudgeMockClient()},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )
    llm_judge = LLMJudge(llm_gateway=gateway, pass_threshold=0.75)
    llm_verdict = await llm_judge.evaluate(
        question="What is the uptime SLA?",
        answer="99.9% monthly uptime [1].",
        expected_answer="99.9% monthly uptime.",
        expected_sources=["sla.md"],
        evidence_keywords=["99.9%"],
        evidence_texts=["The API guarantees 99.9% monthly uptime."],
        citations=citations,
    )
    assert llm_verdict.passed is True
    assert llm_verdict.groundedness == 0.95
    assert llm_verdict.reason == "Verified"


@pytest.mark.asyncio
async def test_rag_eval_runner_executes_cleanly_in_mock_mode():
    """Verify full evaluation runner computes retrieval ablations and e2e baselines."""
    report = await run_baseline_evaluation(llm_mode="mock")
    assert report["corpus_documents"] == 5
    assert report["indexed_chunks"] >= 10
    assert report["retrieval_ablations"]["hybrid_plus_rerank"]["recall_at_5"] == 1.0
    assert report["retrieval_ablations"]["hybrid_plus_rerank"]["mrr"] == 1.0
    assert report["end_to_end"]["total_questions"] == 12
