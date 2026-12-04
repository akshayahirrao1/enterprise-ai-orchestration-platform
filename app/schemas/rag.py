"""
Pydantic request and response schemas for the RAG subsystem.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.chat import RoutingMetadata, UsageMetadata
from app.tools.base import Role


def _default_allowed_roles() -> list[Role]:
    return ["ADMIN", "ENGINEER", "USER", "READ_ONLY"]


class DocumentInput(BaseModel):
    doc_id: str | None = Field(
        default=None, description="Optional stable document identifier (auto-derived if omitted)"
    )
    source: str = Field(..., min_length=1, description="Origin filename, URI, or document path")
    content: str = Field(..., min_length=1, description="Raw document text or markdown content")
    title: str | None = Field(default=None, description="Optional human-readable document title")
    tenant_id: str = Field(default="default", description="Tenant isolation identifier")
    allowed_roles: list[Role] = Field(
        default_factory=_default_allowed_roles,
        description="Roles authorized to retrieve chunks from this document",
    )


class IngestRequest(BaseModel):
    documents: list[DocumentInput] = Field(..., min_length=1, max_length=100)
    chunk_size: int | None = Field(default=None, ge=100, le=4000)
    chunk_overlap: int | None = Field(default=None, ge=0, le=1000)


class IngestResponse(BaseModel):
    documents_ingested: int
    chunks_created: int
    doc_ids: list[str]
    vector_backend: str


class Citation(BaseModel):
    citation_id: int = Field(..., description="1-based citation number referenced as [1], [2]")
    chunk_id: str
    doc_id: str
    source: str
    title: str
    section: str
    snippet: str
    score: float


class RAGQueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=4000)
    top_k: int = Field(default=4, ge=1, le=20)
    tenant_id: str = Field(default="default")
    retrieval_mode: Literal["hybrid", "dense", "sparse"] = Field(default="hybrid")
    use_reranker: bool = Field(default=True)
    model: str | None = Field(default=None)
    provider: str | None = Field(default=None)


class RAGQueryResponse(BaseModel):
    query: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    retrieved_count: int
    grounded: bool = Field(
        default=True,
        description="False when no relevant evidence was found and generation was withheld",
    )
    model: str
    provider: str
    usage: UsageMetadata
    routing: RoutingMetadata | None = None
    request_id: str


class RAGStatsResponse(BaseModel):
    vector_backend: str
    embedder_type: str
    embedding_dimension: int
    indexed_chunks: int
