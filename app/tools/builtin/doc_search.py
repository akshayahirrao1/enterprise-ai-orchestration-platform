"""
Internal Document Search Tool (precursor to Phase 6 Hybrid RAG Subsystem).
"""

import re
from pathlib import Path

from pydantic import BaseModel, Field

from app.tools.base import BaseTool, ErrorBehavior, Role, ToolContext

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class DocSearchInput(BaseModel):
    query: str = Field(
        ...,
        min_length=2,
        max_length=256,
        description="Search keywords or question for internal enterprise documents",
    )
    top_k: int = Field(default=3, ge=1, le=10)


class DocSearchHit(BaseModel):
    document: str
    score: float
    snippet: str


class DocSearchOutput(BaseModel):
    query: str
    hits: list[DocSearchHit]


class InternalDocSearchTool(BaseTool):
    """Searches internal markdown/text knowledge documents with keyword overlap scoring."""

    name = "internal_doc_search"
    description = "Search internal enterprise documentation and architecture records for evidence."
    input_schema = DocSearchInput
    output_schema = DocSearchOutput
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    timeout_seconds = 5.0
    error_behavior: ErrorBehavior = "return_error"

    def __init__(self, docs_dir: Path) -> None:
        self.docs_dir = docs_dir.resolve()

    async def run(self, validated_input: BaseModel, context: ToolContext) -> DocSearchOutput:
        assert isinstance(validated_input, DocSearchInput)
        if not self.docs_dir.exists():
            return DocSearchOutput(query=validated_input.query, hits=[])

        query_terms = set(_TOKEN_RE.findall(validated_input.query.lower()))
        if not query_terms:
            return DocSearchOutput(query=validated_input.query, hits=[])

        scored_hits: list[DocSearchHit] = []
        for path in sorted(self.docs_dir.rglob("*.md")):
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]
            best_score = 0.0
            best_snippet = ""
            for para in paragraphs:
                para_terms = set(_TOKEN_RE.findall(para.lower()))
                overlap = len(query_terms & para_terms)
                if overlap == 0:
                    continue
                score = round(overlap / len(query_terms), 4)
                if score > best_score:
                    best_score = score
                    best_snippet = para[:300]

            if best_score > 0:
                scored_hits.append(
                    DocSearchHit(
                        document=path.relative_to(self.docs_dir).as_posix(),
                        score=best_score,
                        snippet=best_snippet,
                    )
                )

        scored_hits.sort(key=lambda h: h.score, reverse=True)
        return DocSearchOutput(
            query=validated_input.query,
            hits=scored_hits[: validated_input.top_k],
        )
