"""
Vector Storage Backends: In-Memory (zero-dependency) and Qdrant REST Client.
"""

import math
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, cast

import httpx

from app.tools.base import Role
from app.vector.chunking import ChunkMetadata, DocumentChunk


@dataclass
class VectorRecord:
    """Stored vector paired with chunk text and provenance metadata."""

    chunk: DocumentChunk
    vector: list[float]


@dataclass
class SearchHit:
    """Retrieved candidate chunk with similarity/fusion score and provenance."""

    chunk: DocumentChunk
    score: float
    retrieval_source: str = "dense"


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _matches_filters(
    meta: ChunkMetadata,
    tenant_id: str | None = None,
    role: Role | None = None,
) -> bool:
    if tenant_id is not None and meta.tenant_id != tenant_id:
        return False
    if role is not None and role not in meta.allowed_roles:
        return False
    return True


class BaseVectorStore(ABC):
    """Abstract interface for vector storage and payload-filtered search."""

    backend_name: str = "base"

    @abstractmethod
    async def upsert(self, records: list[VectorRecord]) -> int:
        """Insert or update vector records, returning count stored."""
        pass

    @abstractmethod
    async def search(
        self,
        query_vector: list[float],
        top_k: int = 5,
        tenant_id: str | None = None,
        role: Role | None = None,
    ) -> list[SearchHit]:
        """Perform payload-filtered cosine nearest-neighbor search."""
        pass

    @abstractmethod
    async def list_chunks(
        self,
        tenant_id: str | None = None,
        role: Role | None = None,
    ) -> list[DocumentChunk]:
        """Return chunks matching optional access filters (used for sparse BM25)."""
        pass

    @abstractmethod
    async def delete_by_doc_id(self, doc_id: str) -> int:
        """Delete all chunks belonging to a document ID."""
        pass

    @abstractmethod
    async def count(self) -> int:
        """Return total number of stored chunks."""
        pass


class InMemoryVectorStore(BaseVectorStore):
    """Fast in-memory vector store with payload filtering for unit tests and dev."""

    backend_name: str = "inmemory"

    def __init__(self) -> None:
        self._records: dict[str, VectorRecord] = {}

    async def upsert(self, records: list[VectorRecord]) -> int:
        for rec in records:
            self._records[rec.chunk.chunk_id] = rec
        return len(records)

    async def search(
        self,
        query_vector: list[float],
        top_k: int = 5,
        tenant_id: str | None = None,
        role: Role | None = None,
    ) -> list[SearchHit]:
        scored: list[SearchHit] = []
        for rec in self._records.values():
            if not _matches_filters(rec.chunk.metadata, tenant_id=tenant_id, role=role):
                continue
            sim = _cosine_similarity(query_vector, rec.vector)
            scored.append(SearchHit(chunk=rec.chunk, score=round(sim, 6), retrieval_source="dense"))

        scored.sort(key=lambda hit: hit.score, reverse=True)
        return scored[:top_k]

    async def list_chunks(
        self,
        tenant_id: str | None = None,
        role: Role | None = None,
    ) -> list[DocumentChunk]:
        return [
            rec.chunk
            for rec in self._records.values()
            if _matches_filters(rec.chunk.metadata, tenant_id=tenant_id, role=role)
        ]

    async def delete_by_doc_id(self, doc_id: str) -> int:
        to_delete = [
            cid for cid, rec in self._records.items() if rec.chunk.metadata.doc_id == doc_id
        ]
        for cid in to_delete:
            del self._records[cid]
        return len(to_delete)

    async def count(self) -> int:
        return len(self._records)


class QdrantRESTVectorStore(BaseVectorStore):
    """
    Lightweight Qdrant REST API client using httpx (no heavy SDK dependency required).
    """

    backend_name: str = "qdrant"

    def __init__(
        self,
        url: str = "http://localhost:6333",
        collection_name: str = "enterprise_knowledge",
        dimension: int = 384,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.url = url.rstrip("/")
        self.collection_name = collection_name
        self.dimension = dimension
        self.timeout_seconds = timeout_seconds

    async def ensure_collection(self) -> None:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            check = await client.get(f"{self.url}/collections/{self.collection_name}")
            if check.status_code == 404:
                create_resp = await client.put(
                    f"{self.url}/collections/{self.collection_name}",
                    json={"vectors": {"size": self.dimension, "distance": "Cosine"}},
                )
                create_resp.raise_for_status()

    @staticmethod
    def _point_id(chunk_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))

    @staticmethod
    def _build_filter(tenant_id: str | None, role: Role | None) -> dict[str, Any] | None:
        must: list[dict[str, Any]] = []
        if tenant_id is not None:
            must.append({"key": "tenant_id", "match": {"value": tenant_id}})
        if role is not None:
            must.append({"key": "allowed_roles", "match": {"value": role}})
        return {"must": must} if must else None

    @staticmethod
    def _payload_to_chunk(payload: dict[str, Any]) -> DocumentChunk:
        raw_roles = cast(list[Role], payload.get("allowed_roles", ["USER"]))
        roles: tuple[Role, ...] = tuple(raw_roles)
        return DocumentChunk(
            chunk_id=str(payload["chunk_id"]),
            text=str(payload["text"]),
            metadata=ChunkMetadata(
                doc_id=str(payload["doc_id"]),
                source=str(payload["source"]),
                title=str(payload["title"]),
                section=str(payload["section"]),
                chunk_index=int(payload["chunk_index"]),
                char_start=int(payload["char_start"]),
                char_end=int(payload["char_end"]),
                tenant_id=str(payload["tenant_id"]),
                allowed_roles=roles,
                content_hash=str(payload["content_hash"]),
            ),
        )

    async def upsert(self, records: list[VectorRecord]) -> int:
        if not records:
            return 0
        await self.ensure_collection()
        points = [
            {
                "id": self._point_id(rec.chunk.chunk_id),
                "vector": rec.vector,
                "payload": {
                    "chunk_id": rec.chunk.chunk_id,
                    "text": rec.chunk.text,
                    "doc_id": rec.chunk.metadata.doc_id,
                    "source": rec.chunk.metadata.source,
                    "title": rec.chunk.metadata.title,
                    "section": rec.chunk.metadata.section,
                    "chunk_index": rec.chunk.metadata.chunk_index,
                    "char_start": rec.chunk.metadata.char_start,
                    "char_end": rec.chunk.metadata.char_end,
                    "tenant_id": rec.chunk.metadata.tenant_id,
                    "allowed_roles": list(rec.chunk.metadata.allowed_roles),
                    "content_hash": rec.chunk.metadata.content_hash,
                },
            }
            for rec in records
        ]
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.put(
                f"{self.url}/collections/{self.collection_name}/points?wait=true",
                json={"points": points},
            )
            resp.raise_for_status()
        return len(records)

    async def search(
        self,
        query_vector: list[float],
        top_k: int = 5,
        tenant_id: str | None = None,
        role: Role | None = None,
    ) -> list[SearchHit]:
        body: dict[str, Any] = {
            "vector": query_vector,
            "limit": top_k,
            "with_payload": True,
        }
        qfilter = self._build_filter(tenant_id=tenant_id, role=role)
        if qfilter:
            body["filter"] = qfilter

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(
                f"{self.url}/collections/{self.collection_name}/points/search",
                json=body,
            )
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            points = resp.json().get("result", [])

        return [
            SearchHit(
                chunk=self._payload_to_chunk(pt["payload"]),
                score=round(float(pt["score"]), 6),
                retrieval_source="dense",
            )
            for pt in points
            if pt.get("payload")
        ]

    async def list_chunks(
        self,
        tenant_id: str | None = None,
        role: Role | None = None,
    ) -> list[DocumentChunk]:
        body: dict[str, Any] = {"limit": 1000, "with_payload": True, "with_vector": False}
        qfilter = self._build_filter(tenant_id=tenant_id, role=role)
        if qfilter:
            body["filter"] = qfilter
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(
                f"{self.url}/collections/{self.collection_name}/points/scroll",
                json=body,
            )
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            points = resp.json().get("result", {}).get("points", [])
        return [self._payload_to_chunk(pt["payload"]) for pt in points if pt.get("payload")]

    async def delete_by_doc_id(self, doc_id: str) -> int:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(
                f"{self.url}/collections/{self.collection_name}/points/delete?wait=true",
                json={"filter": {"must": [{"key": "doc_id", "match": {"value": doc_id}}]}},
            )
            if resp.status_code == 404:
                return 0
            resp.raise_for_status()
        return 1

    async def count(self) -> int:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(
                f"{self.url}/collections/{self.collection_name}/points/count",
                json={"exact": True},
            )
            if resp.status_code == 404:
                return 0
            resp.raise_for_status()
            return int(resp.json().get("result", {}).get("count", 0))
