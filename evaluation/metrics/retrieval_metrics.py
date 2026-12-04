"""
Information Retrieval Evaluation Metrics: Recall@K, MRR, and nDCG@K.
"""

import math
import statistics


def deduplicate_sources(sources: list[str]) -> list[str]:
    """Preserve first-appearance order when multiple chunks come from the same document."""
    seen: set[str] = set()
    unique: list[str] = []
    for src in sources:
        if src not in seen:
            seen.add(src)
            unique.append(src)
    return unique


def recall_at_k(retrieved_sources: list[str], expected_sources: list[str], k: int) -> float:
    """Fraction of expected sources present in the top-K unique retrieved sources."""
    if k <= 0:
        raise ValueError("k must be a positive integer.")
    if not expected_sources:
        return 1.0 if not retrieved_sources else 0.0

    unique_top_k = set(deduplicate_sources(retrieved_sources)[:k])
    expected_set = set(expected_sources)
    hits = len(unique_top_k & expected_set)
    return round(hits / len(expected_set), 6)


def reciprocal_rank(retrieved_sources: list[str], expected_sources: list[str]) -> float:
    """Reciprocal of the 1-based rank of the first expected source (0.0 if absent)."""
    if not expected_sources:
        return 0.0
    expected_set = set(expected_sources)
    for rank, src in enumerate(deduplicate_sources(retrieved_sources), start=1):
        if src in expected_set:
            return round(1.0 / rank, 6)
    return 0.0


def ndcg_at_k(retrieved_sources: list[str], expected_sources: list[str], k: int) -> float:
    """Normalized Discounted Cumulative Gain at rank K over unique retrieved sources."""
    if k <= 0:
        raise ValueError("k must be a positive integer.")
    if not expected_sources:
        return 0.0

    expected_set = set(expected_sources)
    top_k = deduplicate_sources(retrieved_sources)[:k]

    dcg = 0.0
    for idx, src in enumerate(top_k, start=1):
        rel = 1.0 if src in expected_set else 0.0
        if rel > 0.0:
            dcg += rel / math.log2(idx + 1)

    ideal_hits = min(len(expected_set), k)
    idcg = sum(1.0 / math.log2(idx + 1) for idx in range(1, ideal_hits + 1))
    if idcg == 0.0:
        return 0.0
    return round(dcg / idcg, 6)


def aggregate_retrieval_metrics(per_query: list[dict[str, float]]) -> dict[str, float]:
    """Compute mean Recall@3, Recall@5, MRR, and nDCG@5 across a query batch."""
    if not per_query:
        return {"recall_at_3": 0.0, "recall_at_5": 0.0, "mrr": 0.0, "ndcg_at_5": 0.0}
    return {
        "recall_at_3": round(statistics.mean(item["recall_at_3"] for item in per_query), 4),
        "recall_at_5": round(statistics.mean(item["recall_at_5"] for item in per_query), 4),
        "mrr": round(statistics.mean(item["reciprocal_rank"] for item in per_query), 4),
        "ndcg_at_5": round(statistics.mean(item["ndcg_at_5"] for item in per_query), 4),
    }
