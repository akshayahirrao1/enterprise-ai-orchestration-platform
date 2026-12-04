"""
Reranking Module optimizing precision@K before RAG context construction.
"""

import re
from abc import ABC, abstractmethod

from app.vector.store import SearchHit

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _bigrams(tokens: list[str]) -> set[tuple[str, str]]:
    return {(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)}


class BaseReranker(ABC):
    """Abstract interface for rescoring retrieved candidate chunks."""

    @abstractmethod
    async def rerank(self, query: str, candidates: list[SearchHit], top_k: int) -> list[SearchHit]:
        """Rescore and return the top_k most relevant candidates."""
        pass


class LexicalCrossReranker(BaseReranker):
    """
    Fast deterministic cross-feature reranker combining:
    - Query term coverage in chunk text
    - Exact ordered bigram proximity bonus
    - Title/section header match boost
    - Prior retrieval score
    """

    async def rerank(self, query: str, candidates: list[SearchHit], top_k: int) -> list[SearchHit]:
        if not candidates:
            return []

        query_tokens = _TOKEN_RE.findall(query.lower())
        query_term_set = set(query_tokens)
        query_bigrams = _bigrams(query_tokens)

        if not query_term_set:
            return candidates[:top_k]

        reranked: list[SearchHit] = []
        for hit in candidates:
            chunk = hit.chunk
            body_tokens = _TOKEN_RE.findall(chunk.text.lower())
            body_term_set = set(body_tokens)
            header_terms = set(
                _TOKEN_RE.findall(f"{chunk.metadata.title} {chunk.metadata.section}".lower())
            )

            term_coverage = len(query_term_set & body_term_set) / len(query_term_set)
            header_coverage = len(query_term_set & header_terms) / len(query_term_set)

            bigram_score = 0.0
            if query_bigrams:
                body_bigrams = _bigrams(body_tokens)
                bigram_score = len(query_bigrams & body_bigrams) / len(query_bigrams)

            # Combined normalized relevance score
            combined = (
                (0.55 * term_coverage)
                + (0.20 * bigram_score)
                + (0.15 * header_coverage)
                + (0.10 * min(1.0, max(0.0, hit.score * 20.0)))
            )

            # Filter out candidates with zero lexical overlap and near-zero dense score
            if term_coverage == 0.0 and header_coverage == 0.0 and hit.score < 0.02:
                continue

            reranked.append(
                SearchHit(
                    chunk=chunk,
                    score=round(combined, 6),
                    retrieval_source=f"{hit.retrieval_source}+reranked",
                )
            )

        reranked.sort(key=lambda h: h.score, reverse=True)
        return reranked[:top_k]
