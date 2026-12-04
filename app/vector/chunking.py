"""
Structure-Aware Document Chunking preserving exact provenance metadata.
"""

from dataclasses import dataclass

from app.tools.base import Role
from app.vector.ingestion import ParsedDocument


@dataclass(frozen=True)
class ChunkMetadata:
    """Provenance and access-control metadata attached to every vector chunk."""

    doc_id: str
    source: str
    title: str
    section: str
    chunk_index: int
    char_start: int
    char_end: int
    tenant_id: str
    allowed_roles: tuple[Role, ...]
    content_hash: str


@dataclass(frozen=True)
class DocumentChunk:
    """Single retrievable text chunk paired with provenance metadata."""

    chunk_id: str
    text: str
    metadata: ChunkMetadata


def _split_with_overlap(
    text: str, chunk_size: int, chunk_overlap: int
) -> list[tuple[str, int, int]]:
    """Split text into chunks respecting whitespace/sentence boundaries where possible."""
    if len(text) <= chunk_size:
        return [(text, 0, len(text))]

    slices: list[tuple[str, int, int]] = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = min(text_len, start + chunk_size)
        if end < text_len:
            # Prefer breaking at paragraph, sentence end, or space inside second half of window
            min_break = start + max(1, chunk_size // 2)
            split_pos = -1
            for sep in ("\n\n", ". ", "\n", " "):
                pos = text.rfind(sep, min_break, end)
                if pos != -1:
                    split_pos = pos + len(sep)
                    break
            if split_pos > start:
                end = split_pos

        fragment = text[start:end].strip()
        if fragment:
            slices.append((fragment, start, end))

        if end >= text_len:
            break
        next_start = max(start + 1, end - chunk_overlap)
        start = next_start

    return slices


def chunk_document(
    document: ParsedDocument,
    chunk_size: int = 500,
    chunk_overlap: int = 80,
) -> list[DocumentChunk]:
    """Chunk a ParsedDocument section-by-section while preserving source metadata."""
    if chunk_size < 50:
        raise ValueError("chunk_size must be at least 50 characters.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be >= 0 and strictly less than chunk_size.")

    chunks: list[DocumentChunk] = []
    chunk_idx = 0
    running_offset = 0

    for section in document.sections:
        for fragment, local_start, local_end in _split_with_overlap(
            section.content, chunk_size=chunk_size, chunk_overlap=chunk_overlap
        ):
            chunk_id = f"{document.doc_id}::chunk-{chunk_idx}"
            chunks.append(
                DocumentChunk(
                    chunk_id=chunk_id,
                    text=fragment,
                    metadata=ChunkMetadata(
                        doc_id=document.doc_id,
                        source=document.source,
                        title=document.title,
                        section=section.heading,
                        chunk_index=chunk_idx,
                        char_start=running_offset + local_start,
                        char_end=running_offset + local_end,
                        tenant_id=document.tenant_id,
                        allowed_roles=document.allowed_roles,
                        content_hash=document.content_hash,
                    ),
                )
            )
            chunk_idx += 1
        running_offset += len(section.content) + 2

    return chunks
