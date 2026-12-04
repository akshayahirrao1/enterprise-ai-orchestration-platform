"""
Research Agent: Decomposes complex tasks into focused sub-questions and a search plan.
"""

import json
import re
from typing import Any, cast

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent, FailureBehavior
from app.llm.gateway import LLMGateway
from app.orchestrator.model_router import ModelRouter, RoutingContext
from app.tools.base import Role
from app.workflows.state import WorkflowState

_JSON_ARRAY_RE = re.compile(r"\[.*\]", re.DOTALL)


class ResearchInput(BaseModel):
    task: str = Field(..., min_length=1)
    max_subquestions: int = Field(default=3, ge=1, le=5)


class ResearchOutput(BaseModel):
    sub_questions: list[str]
    search_plan: str


class ResearchAgent(BaseAgent):
    """Deconstructs multi-part queries into targeted sub-questions for retrieval."""

    name = "research_agent"
    responsibility = "Decompose user tasks into focused sub-questions and an investigative plan."
    input_schema = ResearchInput
    output_schema = ResearchOutput
    allowed_tools: set[str] = {"internal_doc_search"}
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    failure_behavior: FailureBehavior = "degrade"

    def __init__(self, llm_gateway: LLMGateway, model_router: ModelRouter) -> None:
        self.llm_gateway = llm_gateway
        self.model_router = model_router

    @staticmethod
    def _heuristic_decompose(task: str, max_subquestions: int) -> list[str]:
        parts = [p.strip(" ?.") for p in re.split(r"\band\b|\?", task, flags=re.I) if p.strip()]
        unique: list[str] = []
        for part in parts:
            if len(part) >= 4 and part not in unique:
                unique.append(part)
        if not unique:
            return [task]
        return unique[:max_subquestions]

    async def execute(self, state: WorkflowState) -> dict[str, Any]:
        role = cast(Role, state.get("role", "USER"))
        self.check_role_permission(role)

        parsed_in = ResearchInput(task=state.get("task", ""))
        decision = self.model_router.route(
            RoutingContext(
                prompt=parsed_in.task,
                latency_sla="low",
                available_providers=set(self.llm_gateway.providers.keys()),
            )
        )

        sub_questions: list[str] = []
        search_plan = "Decomposed query using heuristic fallback."

        try:
            res = await self.llm_gateway.generate(
                prompt=(
                    f"Break the following task into up to {parsed_in.max_subquestions} concise "
                    "search sub-questions. Output ONLY a JSON list of strings.\n\n"
                    f"Task: {parsed_in.task}"
                ),
                model=decision.model_id,
                provider=decision.provider,
                temperature=0.1,
                max_tokens=200,
                request_id=state.get("request_id"),
            )
            match = _JSON_ARRAY_RE.search(res.content)
            if match:
                raw_list = json.loads(match.group(0))
                if isinstance(raw_list, list):
                    sub_questions = [
                        str(q).strip() for q in raw_list if isinstance(q, str) and q.strip()
                    ][: parsed_in.max_subquestions]
                    search_plan = f"LLM-decomposed via {decision.model_id}"
        except Exception as exc:
            if self.failure_behavior == "raise":
                raise
            search_plan = f"Degraded to heuristic decomposition ({exc})"

        if not sub_questions:
            sub_questions = self._heuristic_decompose(parsed_in.task, parsed_in.max_subquestions)

        validated_out = ResearchOutput(sub_questions=sub_questions, search_plan=search_plan)
        meta = self.append_trace(state, self.name)
        meta["sub_questions"] = validated_out.sub_questions
        meta["search_plan"] = validated_out.search_plan

        return {
            "selected_model": decision.model_id,
            "selected_provider": decision.provider,
            "metadata": meta,
        }
