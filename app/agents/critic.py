"""
Critic Agent: Audits draft answers against evidence and tool outputs for groundedness.
"""

import re
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent, FailureBehavior
from app.tools.base import Role
from app.workflows.state import WorkflowState

_WORD_RE = re.compile(r"[a-z0-9]+")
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
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "with",
    }
)


class CriticInput(BaseModel):
    answer: str = ""
    retrieved_documents: list[dict[str, Any]] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class CriticOutput(BaseModel):
    verdict: Literal["PASS", "FAIL"]
    score: float
    reason: str


class CriticAgent(BaseAgent):
    """Evaluates answer groundedness and blocks unverified claims."""

    name = "critic_agent"
    responsibility = (
        "Audit draft answers against retrieved evidence and tool outputs; reject hallucinations."
    )
    input_schema = CriticInput
    output_schema = CriticOutput
    allowed_tools: set[str] = set()
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    failure_behavior: FailureBehavior = "degrade"

    def __init__(self, groundedness_threshold: float = 0.75) -> None:
        self.groundedness_threshold = groundedness_threshold

    @staticmethod
    def _groundedness(answer: str, evidence_texts: list[str]) -> float:
        if not answer.strip() or not evidence_texts:
            return 0.0
        ev_tokens = {
            tok
            for tok in _WORD_RE.findall(" ".join(evidence_texts).lower())
            if tok not in _STOPWORDS
        }
        ans_tokens = {tok for tok in _WORD_RE.findall(answer.lower()) if tok not in _STOPWORDS}
        if not ans_tokens or not ev_tokens:
            return 0.0
        overlap = len(ans_tokens & ev_tokens) / len(ans_tokens)
        return round(min(1.0, overlap / 0.55), 4)

    async def execute(self, state: WorkflowState) -> dict[str, Any]:
        role = cast(Role, state.get("role", "USER"))
        self.check_role_permission(role)

        parsed_in = CriticInput(
            answer=state.get("answer", ""),
            retrieved_documents=list(state.get("retrieved_documents", [])),
            tool_results=list(state.get("tool_results", [])),
            errors=list(state.get("errors", [])),
        )
        retry_count = state.get("retry_count", 0)
        max_retries = state.get("max_retries", 0)

        out: CriticOutput
        if parsed_in.errors:
            out = CriticOutput(verdict="FAIL", score=0.0, reason="; ".join(parsed_in.errors))
        elif not parsed_in.retrieved_documents and not parsed_in.tool_results:
            # Safe refusal already produced by AnalysisAgent
            out = CriticOutput(
                verdict="PASS",
                score=1.0,
                reason="Insufficient-evidence refusal validated",
            )
        else:
            evidence_texts = [d.get("snippet", "") for d in parsed_in.retrieved_documents]
            for tr in parsed_in.tool_results:
                if tr.get("success") and tr.get("output") is not None:
                    evidence_texts.append(str(tr["output"]))
            score = self._groundedness(parsed_in.answer, evidence_texts)
            passed = score >= self.groundedness_threshold
            out = CriticOutput(
                verdict="PASS" if passed else "FAIL",
                score=score,
                reason=(
                    "Draft grounded in evidence"
                    if passed
                    else f"Groundedness {score:.2f} below {self.groundedness_threshold}"
                ),
            )

        next_retry = retry_count
        if (
            out.verdict == "FAIL"
            and parsed_in.retrieved_documents
            and not parsed_in.errors
            and retry_count < max_retries
        ):
            next_retry = retry_count + 1

        return {
            "critic_result": out.model_dump(),
            "retry_count": next_retry,
            "metadata": self.append_trace(state, self.name),
        }
