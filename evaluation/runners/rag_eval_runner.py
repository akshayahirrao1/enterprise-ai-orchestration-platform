"""
Automated RAG Evaluation Runner measuring Retrieval (Recall@K, MRR, nDCG@K)
and Generation (Groundedness, Answer Relevance, Citation Correctness).

Usage:
    python -m evaluation.runners.rag_eval_runner --llm ollama --model llama3.2:latest
    python -m evaluation.runners.rag_eval_runner --llm mock
"""

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path
from typing import Any, Literal

from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.llm.ollama import OllamaClient
from app.schemas.rag import DocumentInput, IngestRequest, RAGQueryRequest
from app.services.rag import RAGService
from app.vector.embeddings import DeterministicHashEmbedder
from app.vector.store import InMemoryVectorStore
from evaluation.judges.groundedness_judge import BaseJudge, DeterministicHeuristicJudge
from evaluation.metrics.retrieval_metrics import (
    aggregate_retrieval_metrics,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)

DATASETS_DIR = Path(__file__).resolve().parent.parent / "datasets"


def load_json_dataset(path: Path) -> list[dict[str, Any]]:
    return list(json.loads(path.read_text(encoding="utf-8")))


async def evaluate_retrieval_mode(
    rag_service: RAGService,
    qa_items: list[dict[str, Any]],
    mode: Literal["dense", "sparse", "hybrid"],
    use_reranker: bool,
    top_k: int = 5,
) -> dict[str, float]:
    """Measure Recall@3, Recall@5, MRR, and nDCG@5 for a retrieval configuration."""
    per_query: list[dict[str, float]] = []
    for item in qa_items:
        candidate_k = max(top_k * 2, 6) if use_reranker else top_k
        hits = await rag_service.retriever.retrieve(
            query=item["question"],
            top_k=candidate_k,
            mode=mode,
            role="USER",
        )
        if use_reranker and hits:
            hits = await rag_service.reranker.rerank(
                query=item["question"], candidates=hits, top_k=top_k
            )
        retrieved_sources = [h.chunk.metadata.source for h in hits]
        expected_sources = item["expected_sources"]
        per_query.append(
            {
                "recall_at_3": recall_at_k(retrieved_sources, expected_sources, k=3),
                "recall_at_5": recall_at_k(retrieved_sources, expected_sources, k=5),
                "reciprocal_rank": reciprocal_rank(retrieved_sources, expected_sources),
                "ndcg_at_5": ndcg_at_k(retrieved_sources, expected_sources, k=5),
            }
        )
    return aggregate_retrieval_metrics(per_query)


async def evaluate_end_to_end(
    rag_service: RAGService,
    qa_items: list[dict[str, Any]],
    judge: BaseJudge,
    retrieval_mode: Literal["dense", "sparse", "hybrid"] = "hybrid",
    use_reranker: bool = True,
    top_k: int = 4,
) -> dict[str, Any]:
    """Run full RAG query pipeline and evaluate retrieval + generation metrics."""
    retrieval_rows: list[dict[str, float]] = []
    gen_rows: list[dict[str, Any]] = []
    latencies_ms: list[float] = []

    for item in qa_items:
        t0 = time.perf_counter()
        resp = await rag_service.query(
            request=RAGQueryRequest(
                query=item["question"],
                top_k=top_k,
                retrieval_mode=retrieval_mode,
                use_reranker=use_reranker,
            ),
            role="USER",
            request_id=f"eval-{item['id']}",
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)

        retrieved_sources = [c.source for c in resp.citations]
        expected_sources = item["expected_sources"]
        retrieval_rows.append(
            {
                "recall_at_3": recall_at_k(retrieved_sources, expected_sources, k=3),
                "recall_at_5": recall_at_k(retrieved_sources, expected_sources, k=5),
                "reciprocal_rank": reciprocal_rank(retrieved_sources, expected_sources),
                "ndcg_at_5": ndcg_at_k(retrieved_sources, expected_sources, k=5),
            }
        )

        verdict = await judge.evaluate(
            question=item["question"],
            answer=resp.answer,
            expected_answer=item["expected_answer"],
            expected_sources=expected_sources,
            evidence_keywords=item["evidence_keywords"],
            evidence_texts=[c.snippet for c in resp.citations],
            citations=resp.citations,
        )
        gen_rows.append(
            {
                "id": item["id"],
                "grounded": resp.grounded,
                "groundedness": verdict.groundedness,
                "answer_relevance": verdict.answer_relevance,
                "citation_correctness": verdict.citation_correctness,
                "passed": verdict.passed,
            }
        )

    retrieval_summary = aggregate_retrieval_metrics(retrieval_rows)
    sorted_lat = sorted(latencies_ms)
    p95_idx = min(len(sorted_lat) - 1, max(0, int(round(0.95 * (len(sorted_lat) - 1)))))

    return {
        "total_questions": len(qa_items),
        "retrieval": retrieval_summary,
        "generation": {
            "mean_groundedness": round(statistics.mean(r["groundedness"] for r in gen_rows), 4),
            "mean_answer_relevance": round(
                statistics.mean(r["answer_relevance"] for r in gen_rows), 4
            ),
            "mean_citation_correctness": round(
                statistics.mean(r["citation_correctness"] for r in gen_rows), 4
            ),
            "pass_rate_pct": round(
                (sum(1 for r in gen_rows if r["passed"]) / max(1, len(gen_rows))) * 100.0, 1
            ),
        },
        "latency": {
            "mean_ms": round(statistics.mean(sorted_lat), 2),
            "p95_ms": round(sorted_lat[p95_idx], 2),
        },
        "per_item": gen_rows,
    }


async def run_baseline_evaluation(
    llm_mode: Literal["ollama", "mock"] = "mock",
    model_name: str = "llama3.2:latest",
    ollama_url: str = "http://localhost:11434",
) -> dict[str, Any]:
    """Ingest benchmark corpus, run retrieval ablations, and run end-to-end RAG evaluation."""
    corpus_docs = load_json_dataset(DATASETS_DIR / "enterprise_corpus.json")
    qa_items = load_json_dataset(DATASETS_DIR / "enterprise_rag_eval.json")

    if llm_mode == "ollama":
        client = OllamaClient(
            base_url=ollama_url,
            default_model=model_name,
            timeout_seconds=120.0,
        )
        if not await client.health_check():
            raise RuntimeError(f"Ollama is unavailable at {ollama_url}")
        gateway = LLMGateway(
            providers={"ollama": client},
            default_provider="ollama",
            max_retries=1,
            base_wait_seconds=0.5,
        )
    else:
        gateway = LLMGateway(
            providers={"mock": MockLLMClient(default_model="mock-model", simulate_latency_ms=1.0)},
            default_provider="mock",
            max_retries=0,
            base_wait_seconds=0.0,
        )

    rag_service = RAGService(
        embedder=DeterministicHashEmbedder(dimension=384),
        vector_store=InMemoryVectorStore(),
        llm_gateway=gateway,
        default_chunk_size=350,
        default_chunk_overlap=50,
    )

    ingest_res = await rag_service.ingest(
        IngestRequest(documents=[DocumentInput(**doc) for doc in corpus_docs])
    )

    ablations = {
        "dense_only": await evaluate_retrieval_mode(
            rag_service, qa_items, mode="dense", use_reranker=False
        ),
        "sparse_bm25": await evaluate_retrieval_mode(
            rag_service, qa_items, mode="sparse", use_reranker=False
        ),
        "hybrid_no_rerank": await evaluate_retrieval_mode(
            rag_service, qa_items, mode="hybrid", use_reranker=False
        ),
        "hybrid_plus_rerank": await evaluate_retrieval_mode(
            rag_service, qa_items, mode="hybrid", use_reranker=True
        ),
    }

    e2e_report = await evaluate_end_to_end(
        rag_service=rag_service,
        qa_items=qa_items,
        judge=DeterministicHeuristicJudge(pass_threshold=0.75),
        retrieval_mode="hybrid",
        use_reranker=True,
        top_k=4,
    )

    return {
        "llm_mode": llm_mode,
        "model": model_name if llm_mode == "ollama" else "mock-model",
        "corpus_documents": ingest_res.documents_ingested,
        "indexed_chunks": ingest_res.chunks_created,
        "retrieval_ablations": ablations,
        "end_to_end": e2e_report,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 7 RAG Baseline Evaluation")
    parser.add_argument("--llm", choices=["ollama", "mock"], default="mock")
    parser.add_argument("--model", default="llama3.2:latest")
    parser.add_argument("--ollama-url", default="http://localhost:11434")
    args = parser.parse_args()

    report = await run_baseline_evaluation(
        llm_mode=args.llm,
        model_name=args.model,
        ollama_url=args.ollama_url,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
