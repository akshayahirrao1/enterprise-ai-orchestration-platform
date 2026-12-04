"""
Text Embedding Providers: deterministic offline hash embedder and Ollama embedder.
"""

import hashlib
import math
import re
from abc import ABC, abstractmethod

import httpx

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


class BaseEmbedder(ABC):
    """Abstract embedding interface decoupling RAG from specific embedding backends."""

    dimension: int

    @abstractmethod
    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document texts into float vectors."""
        pass

    async def embed_query(self, query: str) -> list[float]:
        """Embed a single search query."""
        vectors = await self.embed_texts([query])
        return vectors[0]


class DeterministicHashEmbedder(BaseEmbedder):
    """
    Lightweight, zero-download deterministic embedding generator using signed
    token + character-trigram feature hashing. Ideal for offline dev and CI.
    """

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec

        features: list[str] = list(tokens)
        for token in tokens:
            if len(token) >= 4:
                for i in range(len(token) - 2):
                    features.append(token[i : i + 3])

        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            val = int.from_bytes(digest, "little")
            idx = val % self.dimension
            sign = 1.0 if ((val >> 8) & 1) == 0 else -1.0
            vec[idx] += sign

        return _l2_normalize(vec)

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]


class OllamaEmbedder(BaseEmbedder):
    """Calls a local Ollama instance (/api/embed) for dense neural embeddings."""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "nomic-embed-text",
        dimension: int = 768,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dimension = dimension
        self.timeout_seconds = timeout_seconds

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": texts},
            )
            response.raise_for_status()
            data = response.json()
            embeddings: list[list[float]] = data.get("embeddings", [])
            if embeddings:
                self.dimension = len(embeddings[0])
            return [_l2_normalize([float(x) for x in vec]) for vec in embeddings]
