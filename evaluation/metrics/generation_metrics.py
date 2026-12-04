"""
RAG Generation Evaluation Metrics: Groundedness, Answer Relevance, and Citation Correctness.
"""

import re

from app.schemas.rag import Citation

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.%][0-9]+)?")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_INLINE_CITE_RE = re.compile(r"\[(\d+)\]")

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "was",
        "were",
        "will",
        "with",
    }
)


def _content_tokens(text: str) -> set[str]:
    cleaned = _INLINE_CITE_RE.sub("", text.lower())
    return {tok for tok in _TOKEN_RE.findall(cleaned) if tok not in _STOPWORDS and len(tok) > 1}


def groundedness_score(answer: str, evidence_texts: list[str]) -> float:
    """
    Measure the fraction of substantive answer claims supported by retrieved evidence.
    """
    if not answer.strip() or not evidence_texts:
        return 0.0

    evidence_tokens = _content_tokens(" ".join(evidence_texts))
    if not evidence_tokens:
        return 0.0

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(answer.strip()) if s.strip()]
    if not sentences:
        return 0.0

    claim_scores: list[float] = []
    for sentence in sentences:
        sent_tokens = _content_tokens(sentence)
        if not sent_tokens:
            continue
        overlap_ratio = len(sent_tokens & evidence_tokens) / len(sent_tokens)
        claim_scores.append(min(1.0, overlap_ratio / 0.6))

    if not claim_scores:
        return 0.0
    return round(sum(claim_scores) / len(claim_scores), 4)


def answer_relevance_score(
    question: str,
    answer: str,
    expected_answer: str,
    evidence_keywords: list[str],
) -> float:
    """
    Measure whether the answer addresses the question and includes key expected facts.
    """
    if not answer.strip():
        return 0.0

    lowered_answer = answer.lower()
    if evidence_keywords:
        kw_hits = sum(1 for kw in evidence_keywords if kw.lower() in lowered_answer)
        keyword_coverage = kw_hits / len(evidence_keywords)
    else:
        keyword_coverage = 1.0

    expected_tokens = _content_tokens(expected_answer)
    answer_tokens = _content_tokens(answer)
    ref_overlap = (
        len(expected_tokens & answer_tokens) / len(expected_tokens) if expected_tokens else 0.0
    )

    q_tokens = _content_tokens(question)
    q_overlap = len(q_tokens & answer_tokens) / len(q_tokens) if q_tokens else 0.0

    score = (0.55 * keyword_coverage) + (0.30 * min(1.0, ref_overlap / 0.5)) + (0.15 * q_overlap)
    return round(min(1.0, score), 4)


def citation_correctness_score(
    answer: str,
    citations: list[Citation],
    expected_sources: list[str],
) -> float:
    """
    Measure whether inline citations [1], [2] and returned Citation records map to
    valid retrieved indices and match expected ground-truth sources.
    """
    if not expected_sources:
        return 1.0 if not citations else 0.0
    if not citations:
        return 0.0

    expected_set = set(expected_sources)
    cited_by_id = {c.citation_id: c for c in citations}

    inline_nums = [int(m.group(1)) for m in _INLINE_CITE_RE.finditer(answer)]
    if inline_nums:
        valid_inline = [
            num
            for num in inline_nums
            if num in cited_by_id and cited_by_id[num].source in expected_set
        ]
        inline_precision = len(valid_inline) / len(inline_nums)
    else:
        # No inline [n] marker emitted; evaluate top returned citation provenance precision
        matching_citations = sum(1 for c in citations if c.source in expected_set)
        inline_precision = 0.5 * (matching_citations / len(citations))

    returned_sources = {c.source for c in citations}
    source_recall = len(returned_sources & expected_set) / len(expected_set)
    return round(min(1.0, (0.6 * inline_precision) + (0.4 * source_recall)), 4)
