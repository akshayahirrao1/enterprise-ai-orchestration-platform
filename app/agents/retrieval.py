"""
Retrieval Agent: Executes RBAC-filtered hybrid retrieval + reranking across sub-questions.
"""

from typing import Any, cast

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent, FailureBehavior
from app.tools.base import Role
from app.vector.embeddings import BaseEmbedder
from app.vector.hybrid import HybridRetriever
from app.vector.reranker import BaseReranker, LexicalCrossReranker
from app.vector.store import BaseVectorStore, SearchHit
from app.workflows.state import WorkflowState


class RetrievalInput(BaseModel):
    queries: list[str] = Field(..., min_length=1)
    tenant_id: str = "default"
    role: Role = "USER"
    top_k: int = Field(default=4, ge=1, le=20)


class RetrievalOutput(BaseModel):
    documents: list[dict[str, Any]]
    total_retrieved: int


class RetrievalAgent(BaseAgent):
    """Fetches and deduplicates authorized evidence chunks via hybrid RAG search."""

    name = "retrieval_agent"
    responsibility = (
        "Retrieve, fuse (dense + BM25), and rerank authorized documents across sub-questions."
    )
    input_schema = RetrievalInput
    output_schema = RetrievalOutput
    allowed_tools: set[str] = {"internal_doc_search", "file_search"}
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    failure_behavior: FailureBehavior = "degrade"

    def __init__(
        self,
        embedder: BaseEmbedder,
        vector_store: BaseVectorStore,
        reranker: BaseReranker | None = None,
    ) -> None:
        self.retriever = HybridRetriever(vector_store=vector_store, embedder=embedder)
        self.reranker = reranker or LexicalCrossReranker()

    async def execute(self, state: WorkflowState) -> dict[str, Any]:
        role = cast(Role, state.get("role", "USER"))
        self.check_role_permission(role)

        meta = dict(state.get("metadata", {}))
        raw_queries = meta.get("sub_questions") or [state.get("task", "")]
        parsed_in = RetrievalInput(
            queries=[str(q) for q in raw_queries if str(q).strip()] or [state.get("task", "")],
            tenant_id=state.get("tenant_id", "default"),
            role=role,
            top_k=4,
        )

        errors = list(state.get("errors", []))
        merged_by_chunk: dict[str, SearchHit] = {}

        try:
            for query in parsed_in.queries:
                hits = await self.retriever.retrieve(
                    query=query,
                    top_k=parsed_in.top_k * 2,
                    mode="hybrid",
                    tenant_id=parsed_in.tenant_id,
                    role=parsed_in.role,
                )
                if hits:
                    hits = await self.reranker.rerank(
                        query=query, candidates=hits, top_k=parsed_in.top_k
                    )
                for hit in hits:
                    existing = merged_by_chunk.get(hit.chunk.chunk_id)
                    if existing is None or hit.score > existing.score:
                        merged_by_chunk[hit.chunk.chunk_id] = hit
        except Exception as exc:
            if self.failure_behavior == "raise":
                raise
            errors.append(f"RetrievalAgent failed: {exc}")

        ranked_hits = sorted(merged_by_chunk.values(), key=lambda h: h.score, reverse=True)[
            : parsed_in.top_k
        ]
        docs_payload = [
            {
                "chunk_id": h.chunk.chunk_id,
                "doc_id": h.chunk.metadata.doc_id,
                "source": h.chunk.metadata.source,
                "title": h.chunk.metadata.title,
                "section": h.chunk.metadata.section,
                "score": h.score,
                "snippet": h.chunk.text[:300],
            }
            for h in ranked_hits
        ]

        validated_out = RetrievalOutput(documents=docs_payload, total_retrieved=len(docs_payload))
        return {
            "retrieved_documents": validated_out.documents,
            "errors": errors,
            "metadata": self.append_trace(state, self.name),
        }
