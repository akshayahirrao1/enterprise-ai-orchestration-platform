"""
Hybrid Retrieval combining Dense Vector Search, Sparse BM25 Lexical Search,
and Reciprocal Rank Fusion (RRF).
"""

import math
import re
from collections import Counter
from typing import Literal

from app.tools.base import Role
from app.vector.chunking import DocumentChunk
from app.vector.embeddings import BaseEmbedder
from app.vector.store import BaseVectorStore, SearchHit

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


class BM25Retriever:
    """Pure-Python Okapi BM25 lexical retriever over authorized chunks."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def search(self, query: str, chunks: list[DocumentChunk], top_k: int = 5) -> list[SearchHit]:
        if not chunks:
            return []
        query_terms = _tokenize(query)
        if not query_terms:
            return []

        doc_tokens = [
            _tokenize(f"{c.metadata.title} {c.metadata.section} {c.text}") for c in chunks
        ]
        n_docs = len(doc_tokens)
        avg_dl = sum(len(toks) for toks in doc_tokens) / max(1, n_docs)

        df: Counter[str] = Counter()
        for toks in doc_tokens:
            for term in set(toks):
                df[term] += 1

        hits: list[SearchHit] = []
        for chunk, toks in zip(chunks, doc_tokens, strict=False):
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for term in query_terms:
                freq = tf.get(term, 0)
                if freq == 0:
                    continue
                doc_freq = df.get(term, 0)
                idf = math.log(((n_docs - doc_freq + 0.5) / (doc_freq + 0.5)) + 1.0)
                denom = freq + self.k1 * (1.0 - self.b + self.b * (dl / max(1.0, avg_dl)))
                score += idf * ((freq * (self.k1 + 1.0)) / denom)

            if score > 0.0:
                hits.append(
                    SearchHit(chunk=chunk, score=round(score, 6), retrieval_source="sparse")
                )

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]


def reciprocal_rank_fusion(
    dense_hits: list[SearchHit],
    sparse_hits: list[SearchHit],
    k: int = 60,
    top_k: int = 10,
) -> list[SearchHit]:
    """Fuse dense and sparse ranked lists using Reciprocal Rank Fusion (RRF)."""
    rrf_scores: dict[str, float] = {}
    chunks_by_id: dict[str, DocumentChunk] = {}

    for rank, hit in enumerate(dense_hits, start=1):
        cid = hit.chunk.chunk_id
        chunks_by_id[cid] = hit.chunk
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (k + rank))

    for rank, hit in enumerate(sparse_hits, start=1):
        cid = hit.chunk.chunk_id
        chunks_by_id[cid] = hit.chunk
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (k + rank))

    fused = [
        SearchHit(chunk=chunks_by_id[cid], score=round(score, 6), retrieval_source="hybrid")
        for cid, score in rrf_scores.items()
    ]
    fused.sort(key=lambda h: h.score, reverse=True)
    return fused[:top_k]


class HybridRetriever:
    """Executes dense, sparse (BM25), or hybrid (RRF) retrieval with access filtering."""

    def __init__(
        self,
        vector_store: BaseVectorStore,
        embedder: BaseEmbedder,
        bm25: BM25Retriever | None = None,
    ) -> None:
        self.vector_store = vector_store
        self.embedder = embedder
        self.bm25 = bm25 or BM25Retriever()

    async def retrieve(
        self,
        query: str,
        top_k: int = 5,
        mode: Literal["hybrid", "dense", "sparse"] = "hybrid",
        tenant_id: str | None = None,
        role: Role | None = None,
    ) -> list[SearchHit]:
        candidate_k = max(top_k * 3, 10)

        dense_hits: list[SearchHit] = []
        sparse_hits: list[SearchHit] = []

        if mode in ("hybrid", "dense"):
            query_vec = await self.embedder.embed_query(query)
            dense_hits = await self.vector_store.search(
                query_vector=query_vec,
                top_k=candidate_k,
                tenant_id=tenant_id,
                role=role,
            )

        if mode in ("hybrid", "sparse"):
            authorized_chunks = await self.vector_store.list_chunks(tenant_id=tenant_id, role=role)
            sparse_hits = self.bm25.search(query=query, chunks=authorized_chunks, top_k=candidate_k)

        if mode == "dense":
            return [h for h in dense_hits[:top_k] if h.score > 0.0]
        if mode == "sparse":
            return sparse_hits[:top_k]

        return reciprocal_rank_fusion(dense_hits=dense_hits, sparse_hits=sparse_hits, top_k=top_k)
