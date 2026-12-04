"""
Complete RAG Service: Ingestion, Hybrid Retrieval, Reranking, Context Construction,
Citation-Grounded Generation, and Insufficient-Evidence Safety.
"""

import re
from functools import lru_cache

from app.config.settings import Settings, get_settings
from app.llm.gateway import LLMGateway
from app.observability.metrics import get_metrics_registry
from app.observability.tracing import get_tracer
from app.orchestrator.model_router import ModelRouter, RoutingContext
from app.schemas.chat import RoutingMetadata, UsageMetadata
from app.schemas.rag import (
    Citation,
    IngestRequest,
    IngestResponse,
    RAGQueryRequest,
    RAGQueryResponse,
    RAGStatsResponse,
)
from app.security.guardrails import (
    GuardrailEngine,
    get_guardrail_engine,
    sanitize_untrusted_text,
)
from app.tools.base import Role
from app.vector.chunking import DocumentChunk, chunk_document
from app.vector.embeddings import BaseEmbedder, DeterministicHashEmbedder, OllamaEmbedder
from app.vector.hybrid import HybridRetriever
from app.vector.ingestion import parse_document
from app.vector.reranker import BaseReranker, LexicalCrossReranker
from app.vector.store import (
    BaseVectorStore,
    InMemoryVectorStore,
    QdrantRESTVectorStore,
    SearchHit,
    VectorRecord,
)

_CITATION_TAG_RE = re.compile(r"\[(\d+)\]")

_RAG_SYSTEM_PROMPT = (
    "You are an enterprise knowledge assistant. Answer the user's question using ONLY the "
    "numbered evidence blocks below. Cite each factual claim inline using its bracketed "
    "number such as [1] or [2]. If the evidence does not contain the answer, state clearly "
    "that the provided documentation does not cover it."
)


def build_rag_context(
    hits: list[SearchHit], max_context_chars: int = 4000
) -> tuple[str, list[SearchHit]]:
    """Construct numbered evidence context within character budget."""
    blocks: list[str] = []
    included_hits: list[SearchHit] = []
    total_chars = 0

    for idx, hit in enumerate(hits, start=1):
        meta = hit.chunk.metadata
        clean_text, _ = sanitize_untrusted_text(hit.chunk.text)
        block = (
            f"[{idx}] (Source: {meta.source} | Title: {meta.title} | Section: {meta.section})\n"
            f"{clean_text}"
        )
        if blocks and total_chars + len(block) > max_context_chars:
            break
        blocks.append(block)
        included_hits.append(hit)
        total_chars += len(block) + 2

    return "\n\n".join(blocks), included_hits


def extract_citations(answer: str, included_hits: list[SearchHit]) -> list[Citation]:
    """Map inline citation tags [1], [2] back to source provenance metadata."""
    found_nums: list[int] = []
    for match in _CITATION_TAG_RE.finditer(answer):
        num = int(match.group(1))
        if 1 <= num <= len(included_hits) and num not in found_nums:
            found_nums.append(num)

    # If model omitted inline [n] markers (e.g. mock client), preserve all context evidence
    target_indices = found_nums if found_nums else list(range(1, len(included_hits) + 1))

    citations: list[Citation] = []
    for idx in target_indices:
        hit = included_hits[idx - 1]
        meta = hit.chunk.metadata
        citations.append(
            Citation(
                citation_id=idx,
                chunk_id=hit.chunk.chunk_id,
                doc_id=meta.doc_id,
                source=meta.source,
                title=meta.title,
                section=meta.section,
                snippet=hit.chunk.text[:240],
                score=hit.score,
            )
        )
    return citations


class RAGService:
    """Coordinates document ingestion, hybrid retrieval, reranking, and grounded generation."""

    def __init__(
        self,
        embedder: BaseEmbedder,
        vector_store: BaseVectorStore,
        llm_gateway: LLMGateway,
        model_router: ModelRouter | None = None,
        reranker: BaseReranker | None = None,
        guardrail_engine: GuardrailEngine | None = None,
        default_chunk_size: int = 500,
        default_chunk_overlap: int = 80,
    ) -> None:
        self.embedder = embedder
        self.vector_store = vector_store
        self.llm_gateway = llm_gateway
        self.model_router = model_router
        self.retriever = HybridRetriever(vector_store=vector_store, embedder=embedder)
        self.reranker = reranker or LexicalCrossReranker()
        self.guardrail_engine = guardrail_engine or get_guardrail_engine()
        self.default_chunk_size = default_chunk_size
        self.default_chunk_overlap = default_chunk_overlap

    async def ingest(self, request: IngestRequest) -> IngestResponse:
        """Parse, clean, chunk, embed, and store documents with provenance metadata."""
        chunk_size = request.chunk_size or self.default_chunk_size
        chunk_overlap = (
            request.chunk_overlap
            if request.chunk_overlap is not None
            else self.default_chunk_overlap
        )

        all_chunks: list[DocumentChunk] = []
        doc_ids: list[str] = []

        for doc in request.documents:
            parsed = parse_document(
                source=doc.source,
                raw_content=doc.content,
                doc_id=doc.doc_id,
                title=doc.title,
                tenant_id=doc.tenant_id,
                allowed_roles=tuple(doc.allowed_roles),
            )
            doc_ids.append(parsed.doc_id)
            chunks = chunk_document(parsed, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
            all_chunks.extend(chunks)

        if all_chunks:
            vectors = await self.embedder.embed_texts([c.text for c in all_chunks])
            records = [
                VectorRecord(chunk=chunk, vector=vec)
                for chunk, vec in zip(all_chunks, vectors, strict=True)
            ]
            await self.vector_store.upsert(records)

        return IngestResponse(
            documents_ingested=len(request.documents),
            chunks_created=len(all_chunks),
            doc_ids=doc_ids,
            vector_backend=self.vector_store.backend_name,
        )

    async def query(
        self,
        request: RAGQueryRequest,
        role: Role,
        request_id: str,
    ) -> RAGQueryResponse:
        """Retrieve, rerank, assemble grounded context, generate answer, and attach citations."""
        with get_tracer().start_span(
            "rag.query",
            attributes={
                "retrieval_mode": request.retrieval_mode,
                "tenant_id": request.tenant_id,
                "role": role,
            },
        ) as span:
            response = await self._execute_query(request=request, role=role, request_id=request_id)
            span.set_attribute("grounded", response.grounded)
            span.set_attribute("retrieved_count", response.retrieved_count)
            get_metrics_registry().inc(
                "rag_retrievals_total",
                labels={
                    "mode": request.retrieval_mode,
                    "grounded": str(response.grounded).lower(),
                    "role": role,
                },
            )
            return response

    async def _execute_query(
        self,
        request: RAGQueryRequest,
        role: Role,
        request_id: str,
    ) -> RAGQueryResponse:
        self.guardrail_engine.validate_input(
            request.query,
            request_id=request_id,
            role=role,
            tenant_id=request.tenant_id,
        )
        candidate_k = max(request.top_k * 2, 6) if request.use_reranker else request.top_k
        hits = await self.retriever.retrieve(
            query=request.query,
            top_k=candidate_k,
            mode=request.retrieval_mode,
            tenant_id=request.tenant_id,
            role=role,
        )

        if request.use_reranker and hits:
            hits = await self.reranker.rerank(
                query=request.query, candidates=hits, top_k=request.top_k
            )

        selected_model = request.model
        selected_provider = request.provider
        routing_meta: RoutingMetadata | None = None

        if self.model_router is not None:
            decision = self.model_router.route(
                RoutingContext(
                    prompt=request.query,
                    task_type="rag_policy",
                    explicit_model=request.model,
                    explicit_provider=request.provider,
                    available_providers=set(self.llm_gateway.providers.keys()),
                )
            )
            selected_model = decision.model_id
            selected_provider = decision.provider
            routing_meta = RoutingMetadata(
                selected_model=decision.model_id,
                selected_provider=decision.provider,
                tier=decision.tier,
                task_type=decision.task_type,
                complexity=decision.complexity,
                reason=decision.reason,
            )

        # Safe degradation: do not hallucinate when no evidence is available
        if not hits:
            return RAGQueryResponse(
                query=request.query,
                answer=(
                    "I cannot answer this reliably because no verified supporting evidence "
                    "was found in the authorized knowledge base."
                ),
                citations=[],
                retrieved_count=0,
                grounded=False,
                model=selected_model or "none",
                provider=selected_provider or self.llm_gateway.default_provider,
                usage=UsageMetadata(),
                routing=routing_meta,
                request_id=request_id,
            )

        context_text, included_hits = build_rag_context(hits)
        grounded_prompt = f"Evidence:\n{context_text}\n\nQuestion:\n{request.query}"

        llm_result = await self.llm_gateway.generate(
            prompt=grounded_prompt,
            model=selected_model,
            provider=selected_provider,
            system_prompt=_RAG_SYSTEM_PROMPT,
            temperature=0.2,
            max_tokens=1024,
            request_id=request_id,
        )

        safe_answer = self.guardrail_engine.sanitize_output(
            llm_result.content,
            request_id=request_id,
            role=role,
            tenant_id=request.tenant_id,
        ).sanitized_text
        citations = extract_citations(safe_answer, included_hits)
        return RAGQueryResponse(
            query=request.query,
            answer=safe_answer,
            citations=citations,
            retrieved_count=len(included_hits),
            grounded=True,
            model=llm_result.model,
            provider=llm_result.provider,
            usage=UsageMetadata(
                prompt_tokens=llm_result.prompt_tokens,
                completion_tokens=llm_result.completion_tokens,
                total_tokens=llm_result.prompt_tokens + llm_result.completion_tokens,
                duration_ms=llm_result.duration_ms,
                estimated_cost_usd=llm_result.estimated_cost_usd,
            ),
            routing=routing_meta,
            request_id=request_id,
        )

    async def stats(self) -> RAGStatsResponse:
        """Return index statistics."""
        return RAGStatsResponse(
            vector_backend=self.vector_store.backend_name,
            embedder_type=self.embedder.__class__.__name__,
            embedding_dimension=self.embedder.dimension,
            indexed_chunks=await self.vector_store.count(),
        )


def create_embedder_from_settings(settings: Settings) -> BaseEmbedder:
    """Create configured embedding backend."""
    if settings.embedder_type == "ollama":
        return OllamaEmbedder(
            base_url=settings.ollama_base_url,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
        )
    return DeterministicHashEmbedder(dimension=settings.embedding_dimension)


def create_vector_store_from_settings(settings: Settings) -> BaseVectorStore:
    """Create configured vector database backend."""
    if settings.vector_db_type == "qdrant":
        return QdrantRESTVectorStore(
            url=settings.qdrant_url,
            collection_name=settings.qdrant_collection,
            dimension=settings.embedding_dimension,
        )
    return InMemoryVectorStore()


@lru_cache(maxsize=1)
def get_shared_vector_store() -> BaseVectorStore:
    """Singleton vector store shared across requests when using in-memory/qdrant."""
    return create_vector_store_from_settings(get_settings())
