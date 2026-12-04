"""
Document Ingestion, Parsing, Cleaning, and Deduplication Utilities.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field

from app.tools.base import Role

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\ufeff]")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")


@dataclass(frozen=True)
class DocumentSection:
    """Logical section extracted during parsing."""

    heading: str
    content: str


@dataclass(frozen=True)
class ParsedDocument:
    """Normalized representation of a parsed and cleaned document."""

    doc_id: str
    source: str
    title: str
    cleaned_text: str
    sections: list[DocumentSection]
    content_hash: str
    tenant_id: str = "default"
    allowed_roles: tuple[Role, ...] = ("ADMIN", "ENGINEER", "USER", "READ_ONLY")
    extra_metadata: dict[str, str] = field(default_factory=dict)


def compute_content_hash(text: str) -> str:
    """Compute a deterministic SHA-256 hex digest for deduplication."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_text(raw_text: str) -> str:
    """Normalize line endings, strip control chars, and collapse noisy whitespace."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _CONTROL_CHARS_RE.sub("", normalized)
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in normalized.split("\n")]
    joined = "\n".join(lines)
    joined = _MULTI_NEWLINE_RE.sub("\n\n", joined)
    return joined.strip()


def _parse_json_to_text(raw_text: str) -> str:
    try:
        obj = json.loads(raw_text)
        return json.dumps(obj, indent=2, ensure_ascii=False)
    except json.JSONDecodeError:
        return raw_text


def _extract_markdown_sections(
    cleaned_text: str, default_title: str
) -> tuple[str, list[DocumentSection]]:
    """Split markdown text into heading-labeled sections while inferring document title."""
    title = default_title
    sections: list[DocumentSection] = []
    current_heading = "Overview"
    buffer: list[str] = []

    for line in cleaned_text.split("\n"):
        match = _HEADING_RE.match(line)
        if match:
            level, heading_text = len(match.group(1)), match.group(2).strip()
            if level == 1 and title == default_title:
                title = heading_text
            body = "\n".join(buffer).strip()
            if body:
                sections.append(DocumentSection(heading=current_heading, content=body))
                buffer = []
            current_heading = heading_text
        else:
            buffer.append(line)

    tail = "\n".join(buffer).strip()
    if tail:
        sections.append(DocumentSection(heading=current_heading, content=tail))

    if not sections and cleaned_text:
        sections.append(DocumentSection(heading="Overview", content=cleaned_text))

    return title, sections


def parse_document(
    source: str,
    raw_content: str,
    doc_id: str | None = None,
    title: str | None = None,
    tenant_id: str = "default",
    allowed_roles: tuple[Role, ...] = ("ADMIN", "ENGINEER", "USER", "READ_ONLY"),
) -> ParsedDocument:
    """Parse raw text, markdown, or JSON into a clean, section-indexed ParsedDocument."""
    text_input = (
        _parse_json_to_text(raw_content) if source.lower().endswith(".json") else raw_content
    )
    cleaned = clean_text(text_input)
    if not cleaned:
        raise ValueError(f"Document '{source}' contains no readable text after cleaning.")

    fallback_title = title or source.rsplit("/", maxsplit=1)[-1]
    inferred_title, sections = _extract_markdown_sections(cleaned, default_title=fallback_title)
    final_title = title or inferred_title

    content_hash = compute_content_hash(cleaned)
    resolved_doc_id = doc_id or f"doc-{compute_content_hash(source)[:12]}"

    return ParsedDocument(
        doc_id=resolved_doc_id,
        source=source,
        title=final_title,
        cleaned_text=cleaned,
        sections=sections,
        content_hash=content_hash,
        tenant_id=tenant_id,
        allowed_roles=allowed_roles,
    )
