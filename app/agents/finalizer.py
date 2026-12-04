"""
Finalizer Agent: Formats verified outputs with provenance citations or safe refusal notice.
"""

from typing import Any, cast

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent, FailureBehavior
from app.tools.base import Role
from app.workflows.state import WorkflowState


class FinalizerInput(BaseModel):
    answer: str = ""
    retrieved_documents: list[dict[str, Any]] = Field(default_factory=list)
    critic_result: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)


class FinalizerOutput(BaseModel):
    final_answer: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    verified: bool


class FinalizerAgent(BaseAgent):
    """Produces final user-facing response with structured citations or safe fallback."""

    name = "finalizer_agent"
    responsibility = (
        "Format verified answers with source citations or issue safe refusal on unverified output."
    )
    input_schema = FinalizerInput
    output_schema = FinalizerOutput
    allowed_tools: set[str] = set()
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    failure_behavior: FailureBehavior = "degrade"

    async def execute(self, state: WorkflowState) -> dict[str, Any]:
        role = cast(Role, state.get("role", "USER"))
        self.check_role_permission(role)

        parsed_in = FinalizerInput(
            answer=state.get("answer", ""),
            retrieved_documents=list(state.get("retrieved_documents", [])),
            critic_result=dict(state.get("critic_result", {})),
            errors=list(state.get("errors", [])),
        )

        verdict = parsed_in.critic_result.get("verdict", "FAIL")
        verified = verdict == "PASS" and not parsed_in.errors

        citations = [
            {
                "citation_id": idx,
                "chunk_id": doc.get("chunk_id"),
                "doc_id": doc.get("doc_id"),
                "source": doc.get("source"),
                "section": doc.get("section"),
                "score": doc.get("score"),
            }
            for idx, doc in enumerate(parsed_in.retrieved_documents, start=1)
        ]

        if parsed_in.errors:
            final_answer = f"Request could not be completed safely: {'; '.join(parsed_in.errors)}"
        elif not verified:
            final_answer = (
                "I cannot provide a verified answer because the generated response did not "
                "meet our groundedness verification threshold."
            )
            citations = []
        else:
            final_answer = parsed_in.answer

        out = FinalizerOutput(
            final_answer=final_answer,
            citations=citations,
            verified=verified,
        )
        meta = self.append_trace(state, self.name)
        meta["citations"] = out.citations
        meta["verified"] = out.verified

        return {
            "answer": out.final_answer,
            "metadata": meta,
        }
