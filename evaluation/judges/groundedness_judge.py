"""
Automated Groundedness & Answer Quality Judges (Deterministic + LLM-as-a-Judge).
"""

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.llm.gateway import LLMGateway
from app.schemas.rag import Citation
from evaluation.metrics.generation_metrics import (
    answer_relevance_score,
    citation_correctness_score,
    groundedness_score,
)

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


@dataclass(frozen=True)
class JudgeVerdict:
    """Structured evaluation scores for a single RAG answer."""

    groundedness: float
    answer_relevance: float
    citation_correctness: float
    passed: bool
    reason: str


class BaseJudge(ABC):
    """Abstract judge interface for evaluating generated RAG outputs."""

    @abstractmethod
    async def evaluate(
        self,
        question: str,
        answer: str,
        expected_answer: str,
        expected_sources: list[str],
        evidence_keywords: list[str],
        evidence_texts: list[str],
        citations: list[Citation],
    ) -> JudgeVerdict:
        """Score a generated answer against ground truth and retrieved evidence."""
        pass


class DeterministicHeuristicJudge(BaseJudge):
    """Zero-cost, fast deterministic judge suitable for automated CI gates."""

    def __init__(self, pass_threshold: float = 0.75) -> None:
        self.pass_threshold = pass_threshold

    async def evaluate(
        self,
        question: str,
        answer: str,
        expected_answer: str,
        expected_sources: list[str],
        evidence_keywords: list[str],
        evidence_texts: list[str],
        citations: list[Citation],
    ) -> JudgeVerdict:
        g_score = groundedness_score(answer=answer, evidence_texts=evidence_texts)
        r_score = answer_relevance_score(
            question=question,
            answer=answer,
            expected_answer=expected_answer,
            evidence_keywords=evidence_keywords,
        )
        c_score = citation_correctness_score(
            answer=answer,
            citations=citations,
            expected_sources=expected_sources,
        )
        passed = g_score >= self.pass_threshold and r_score >= 0.5
        return JudgeVerdict(
            groundedness=g_score,
            answer_relevance=r_score,
            citation_correctness=c_score,
            passed=passed,
            reason=f"groundedness={g_score:.2f}, relevance={r_score:.2f}, citation={c_score:.2f}",
        )


class LLMJudge(BaseJudge):
    """LLM-as-a-judge evaluator using LLMGateway with deterministic fallback."""

    def __init__(self, llm_gateway: LLMGateway, pass_threshold: float = 0.75) -> None:
        self.llm_gateway = llm_gateway
        self.pass_threshold = pass_threshold
        self._fallback = DeterministicHeuristicJudge(pass_threshold=pass_threshold)

    async def evaluate(
        self,
        question: str,
        answer: str,
        expected_answer: str,
        expected_sources: list[str],
        evidence_keywords: list[str],
        evidence_texts: list[str],
        citations: list[Citation],
    ) -> JudgeVerdict:
        prompt = (
            "Score the assistant answer on two scales from 0.0 to 1.0:\n"
            "1) groundedness: are all claims supported by the Evidence?\n"
            "2) answer_relevance: does it directly and accurately answer the Question?\n"
            'Respond ONLY with JSON: {"groundedness": 0.0, "answer_relevance": 0.0, "reason": "..."}\n\n'
            f"Question: {question}\n"
            f"Evidence:\n{chr(10).join(evidence_texts[:3])}\n\n"
            f"Answer: {answer}"
        )
        c_score = citation_correctness_score(
            answer=answer, citations=citations, expected_sources=expected_sources
        )
        try:
            res = await self.llm_gateway.generate(
                prompt=prompt, temperature=0.0, max_tokens=160, request_id="eval-judge"
            )
            match = _JSON_BLOCK_RE.search(res.content)
            if not match:
                raise ValueError("No JSON object returned by judge LLM.")
            data = json.loads(match.group(0))
            g_score = round(min(1.0, max(0.0, float(data["groundedness"]))), 4)
            r_score = round(min(1.0, max(0.0, float(data["answer_relevance"]))), 4)
            reason = str(data.get("reason", "llm_judge"))
            return JudgeVerdict(
                groundedness=g_score,
                answer_relevance=r_score,
                citation_correctness=c_score,
                passed=g_score >= self.pass_threshold and r_score >= 0.5,
                reason=reason,
            )
        except Exception:
            return await self._fallback.evaluate(
                question=question,
                answer=answer,
                expected_answer=expected_answer,
                expected_sources=expected_sources,
                evidence_keywords=evidence_keywords,
                evidence_texts=evidence_texts,
                citations=citations,
            )
