"""
RAG API Router exposing ingestion, hybrid retrieval + grounded generation, and index stats.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.gateway import LLMGateway
from app.orchestrator.model_router import ModelRouter
from app.routers.chat import get_model_router
from app.schemas.rag import (
    IngestRequest,
    IngestResponse,
    RAGQueryRequest,
    RAGQueryResponse,
    RAGStatsResponse,
)
from app.services.rag import (
    RAGService,
    create_embedder_from_settings,
    get_shared_vector_store,
)
from app.tools.base import Role
from app.vector.store import BaseVectorStore

router = APIRouter(prefix="/api/v1/rag", tags=["RAG"])


def get_rag_service(
    settings: Annotated[Settings, Depends(get_settings)],
    llm_gateway: Annotated[LLMGateway, Depends(get_llm_gateway)],
    model_router: Annotated[ModelRouter, Depends(get_model_router)],
    vector_store: Annotated[BaseVectorStore, Depends(get_shared_vector_store)],
) -> RAGService:
    """Dependency provider for RAGService."""
    embedder = create_embedder_from_settings(settings)
    return RAGService(
        embedder=embedder,
        vector_store=vector_store,
        llm_gateway=llm_gateway,
        model_router=model_router,
        default_chunk_size=settings.rag_chunk_size,
        default_chunk_overlap=settings.rag_chunk_overlap,
    )


@router.post("/ingest", response_model=IngestResponse, summary="Ingest Documents into RAG")
async def ingest_documents_endpoint(
    payload: IngestRequest,
    rag_service: Annotated[RAGService, Depends(get_rag_service)],
) -> IngestResponse:
    """Parse, clean, chunk, embed, and index documents with source & RBAC metadata."""
    return await rag_service.ingest(payload)


@router.post("/query", response_model=RAGQueryResponse, summary="Query Grounded Knowledge Base")
async def query_rag_endpoint(
    http_request: Request,
    payload: RAGQueryRequest,
    rag_service: Annotated[RAGService, Depends(get_rag_service)],
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
    x_request_id: Annotated[str | None, Header(alias="X-Request-ID")] = None,
) -> RAGQueryResponse:
    """Retrieve evidence via hybrid search + reranking and return a citation-grounded answer."""
    request_id = (
        x_request_id
        or getattr(http_request.state, "request_id", None)
        or f"req-{uuid.uuid4().hex[:12]}"
    )
    return await rag_service.query(request=payload, role=x_user_role, request_id=request_id)


@router.get("/stats", response_model=RAGStatsResponse, summary="RAG Index Statistics")
async def get_rag_stats_endpoint(
    rag_service: Annotated[RAGService, Depends(get_rag_service)],
) -> RAGStatsResponse:
    """Return vector backend, embedder info, and indexed chunk count."""
    return await rag_service.stats()
