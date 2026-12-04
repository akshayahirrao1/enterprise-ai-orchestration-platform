"""
Unit and API tests for Phase 6 Complete RAG Subsystem:
ingestion, cleaning, chunking, embeddings, hybrid search, reranking,
context construction, RBAC/tenant isolation, and citation-grounded generation.
"""

import math

import pytest
from httpx import ASGITransport, AsyncClient

from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.base import LLMResult
from app.llm.gateway import LLMGateway
from app.llm.mock import MockLLMClient
from app.main import create_app
from app.routers.rag import get_shared_vector_store
from app.services.rag import build_rag_context, extract_citations
from app.vector.chunking import chunk_document
from app.vector.embeddings import DeterministicHashEmbedder
from app.vector.hybrid import BM25Retriever, HybridRetriever, reciprocal_rank_fusion
from app.vector.ingestion import clean_text, parse_document
from app.vector.reranker import LexicalCrossReranker
from app.vector.store import InMemoryVectorStore, SearchHit, VectorRecord


def test_clean_parse_and_chunk_preserves_metadata():
    """Verify cleaning, markdown section parsing, and chunk provenance metadata."""
    raw = "# HR Handbook 2026\r\n\r\n## Parental Leave\n\nEligible employees receive 16 weeks paid leave.\x00\n\n\n\n## Sick Leave\n\nEmployees receive 10 paid sick days per year."
    assert "\x00" not in clean_text(raw)

    parsed = parse_document(
        source="docs/hr_handbook.md",
        raw_content=raw,
        tenant_id="acme",
        allowed_roles=("ADMIN", "USER"),
    )
    assert parsed.title == "HR Handbook 2026"
    assert len(parsed.sections) == 2
    assert parsed.sections[0].heading == "Parental Leave"

    chunks = chunk_document(parsed, chunk_size=120, chunk_overlap=20)
    assert len(chunks) >= 2
    assert chunks[0].metadata.source == "docs/hr_handbook.md"
    assert chunks[0].metadata.section == "Parental Leave"
    assert chunks[0].metadata.tenant_id == "acme"
    assert chunks[0].metadata.allowed_roles == ("ADMIN", "USER")


@pytest.mark.asyncio
async def test_embedder_and_inmemory_vector_store_filtering():
    """Verify L2-normalized embeddings, cosine search, tenant & RBAC filtering, and deletion."""
    embedder = DeterministicHashEmbedder(dimension=384)
    store = InMemoryVectorStore()

    vecs = await embedder.embed_texts(
        [
            "Parental leave policy provides 16 weeks paid maternity leave.",
            "Database administrator root credentials rotation schedule.",
        ]
    )
    norm = math.sqrt(sum(v * v for v in vecs[0]))
    assert norm == pytest.approx(1.0, rel=1e-4)

    doc_public = parse_document(
        source="hr.md",
        raw_content="# HR\n\nParental leave policy provides 16 weeks paid maternity leave.",
        doc_id="doc-public",
        tenant_id="acme",
        allowed_roles=("ADMIN", "USER"),
    )
    doc_secret = parse_document(
        source="sec.md",
        raw_content="# Sec\n\nDatabase administrator root credentials rotation schedule.",
        doc_id="doc-secret",
        tenant_id="acme",
        allowed_roles=("ADMIN",),
    )

    c1 = chunk_document(doc_public)[0]
    c2 = chunk_document(doc_secret)[0]
    await store.upsert(
        [VectorRecord(chunk=c1, vector=vecs[0]), VectorRecord(chunk=c2, vector=vecs[1])]
    )
    assert await store.count() == 2

    q_vec = await embedder.embed_query("database root credentials")
    user_hits = await store.search(q_vec, top_k=5, tenant_id="acme", role="USER")
    assert all(h.chunk.metadata.doc_id != "doc-secret" for h in user_hits)

    admin_hits = await store.search(q_vec, top_k=5, tenant_id="acme", role="ADMIN")
    assert admin_hits[0].chunk.metadata.doc_id == "doc-secret"

    other_tenant = await store.search(q_vec, top_k=5, tenant_id="other-org", role="ADMIN")
    assert other_tenant == []

    deleted = await store.delete_by_doc_id("doc-secret")
    assert deleted == 1
    assert await store.count() == 1


@pytest.mark.asyncio
async def test_hybrid_search_bm25_rrf_and_reranker():
    """Verify BM25 exact keyword match, RRF fusion, and cross-feature reranking."""
    embedder = DeterministicHashEmbedder(dimension=128)
    store = InMemoryVectorStore()

    docs = [
        parse_document(
            source="sla.md",
            raw_content="# Service SLA\n\nTarget uptime is 99.9% with P95 latency under 500ms.",
            doc_id="doc-sla",
        ),
        parse_document(
            source="travel.md",
            raw_content="# Travel Policy\n\nMeal reimbursement limit is $75 per day.",
            doc_id="doc-travel",
        ),
    ]
    chunks = [chunk_document(d)[0] for d in docs]
    vecs = await embedder.embed_texts([c.text for c in chunks])
    await store.upsert([VectorRecord(chunk=c, vector=v) for c, v in zip(chunks, vecs, strict=True)])

    bm25 = BM25Retriever()
    sparse_hits = bm25.search("99.9% uptime SLA", chunks=chunks, top_k=2)
    assert sparse_hits[0].chunk.metadata.doc_id == "doc-sla"

    retriever = HybridRetriever(vector_store=store, embedder=embedder)
    hybrid_hits = await retriever.retrieve("uptime SLA 99.9", top_k=2, mode="hybrid")
    assert len(hybrid_hits) >= 1
    assert hybrid_hits[0].chunk.metadata.doc_id == "doc-sla"

    fused = reciprocal_rank_fusion([hybrid_hits[0]], sparse_hits, top_k=2)
    assert fused[0].retrieval_source == "hybrid"

    reranker = LexicalCrossReranker()
    reranked = await reranker.rerank("99.9 uptime SLA", candidates=hybrid_hits, top_k=1)
    assert len(reranked) == 1
    assert reranked[0].chunk.metadata.doc_id == "doc-sla"
    assert reranked[0].retrieval_source.endswith("+reranked")


def test_context_construction_and_citation_extraction():
    """Verify numbered context construction and citation mapping [1], [2]."""
    d1 = parse_document("policy.md", "# Policy\n\nEmployees get 16 weeks leave.", doc_id="d1")
    d2 = parse_document("sla.md", "# SLA\n\nAPI uptime target is 99.9%.", doc_id="d2")
    hits = [
        SearchHit(chunk=chunk_document(d1)[0], score=0.92),
        SearchHit(chunk=chunk_document(d2)[0], score=0.75),
    ]

    ctx_text, included = build_rag_context(hits, max_context_chars=2000)
    assert "[1] (Source: policy.md" in ctx_text
    assert "[2] (Source: sla.md" in ctx_text
    assert len(included) == 2

    citations = extract_citations("Leave is 16 weeks [1].", included)
    assert len(citations) == 1
    assert citations[0].citation_id == 1
    assert citations[0].source == "policy.md"


@pytest.mark.asyncio
async def test_rag_api_ingest_query_citations_and_rbac_end_to_end(test_settings: Settings):
    """Verify full RAG API flow: ingest -> hybrid search -> rerank -> cited answer & RBAC."""

    class _CitedMockClient(MockLLMClient):
        async def generate(self, prompt: str, **kwargs) -> LLMResult:
            return LLMResult(
                content="Under the 2026 policy, employees receive 16 weeks paid maternity leave [1].",
                model="test-model",
                provider="mock",
                prompt_tokens=40,
                completion_tokens=15,
                duration_ms=2.0,
            )

    fresh_store = InMemoryVectorStore()
    gateway = LLMGateway(
        providers={"mock": _CitedMockClient(default_model="test-model")},
        default_provider="mock",
        max_retries=0,
        base_wait_seconds=0.0,
    )

    app = create_app(settings=test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_llm_gateway] = lambda: gateway
    app.dependency_overrides[get_shared_vector_store] = lambda: fresh_store

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Ingest public HR doc + ADMIN-only security doc
        ingest_resp = await client.post(
            "/api/v1/rag/ingest",
            json={
                "documents": [
                    {
                        "source": "docs/2026_hr.md",
                        "title": "2026 HR Policy",
                        "content": "# 2026 HR Policy\n\n## Maternity Leave\nEmployees receive 16 weeks paid maternity leave.",
                        "allowed_roles": ["ADMIN", "ENGINEER", "USER"],
                    },
                    {
                        "source": "docs/vault_keys.md",
                        "title": "Vault Secrets",
                        "content": "# Vault Secrets\n\nMaster root token rotation procedure.",
                        "allowed_roles": ["ADMIN"],
                    },
                ]
            },
        )
        assert ingest_resp.status_code == 200
        ingest_data = ingest_resp.json()
        assert ingest_data["documents_ingested"] == 2
        assert ingest_data["chunks_created"] == 2

        # 2. Stats check
        stats_resp = await client.get("/api/v1/rag/stats")
        assert stats_resp.status_code == 200
        assert stats_resp.json()["indexed_chunks"] == 2

        # 3. Query public HR doc as USER -> grounded answer with [1] citation
        query_resp = await client.post(
            "/api/v1/rag/query",
            headers={"X-User-Role": "USER"},
            json={"query": "maternity leave 2026 policy"},
        )
        assert query_resp.status_code == 200
        q_data = query_resp.json()
        assert q_data["grounded"] is True
        assert q_data["retrieved_count"] == 1
        assert len(q_data["citations"]) == 1
        assert q_data["citations"][0]["source"] == "docs/2026_hr.md"
        assert "[1]" in q_data["answer"]

        # 4. Query ADMIN-only Vault doc as USER -> must NOT leak; returns grounded=False
        denied_resp = await client.post(
            "/api/v1/rag/query",
            headers={"X-User-Role": "USER"},
            json={"query": "master root token rotation"},
        )
        assert denied_resp.status_code == 200
        denied_data = denied_resp.json()
        assert denied_data["grounded"] is False
        assert denied_data["retrieved_count"] == 0
        assert denied_data["citations"] == []
