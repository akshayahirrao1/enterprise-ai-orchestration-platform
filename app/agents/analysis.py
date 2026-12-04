"""
Analysis Agent: Synthesizes retrieved evidence and authorized tool results into a draft answer.
"""

import re
from typing import Any, cast

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent, FailureBehavior
from app.llm.gateway import LLMGateway
from app.orchestrator.model_router import ModelRouter, RoutingContext
from app.security.guardrails import sanitize_untrusted_text
from app.tools.base import Role, ToolContext
from app.tools.registry import ToolRegistry
from app.workflows.state import WorkflowState

_MATH_EXPR_RE = re.compile(r"(\d+(?:\.\d+)?(?:\s*[+\-*/%]\s*\d+(?:\.\d+)?)+)")
_TIME_KEYWORDS_RE = re.compile(
    r"\b(current\s+time|what\s+time|today'?s?\s+date|utc\s+time)\b", re.I
)
_DB_KEYWORDS_RE = re.compile(r"\b(sql|employees\s+table|service_slas|database\s+query)\b", re.I)


class AnalysisInput(BaseModel):
    task: str = Field(..., min_length=1)
    retrieved_documents: list[dict[str, Any]] = Field(default_factory=list)


class AnalysisOutput(BaseModel):
    draft_answer: str
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    used_model: str


class AnalysisAgent(BaseAgent):
    """Combines retrieved evidence and safe tool calls to generate a grounded draft answer."""

    name = "analysis_agent"
    responsibility = (
        "Run authorized supporting tools and synthesize retrieved evidence into a cited draft."
    )
    input_schema = AnalysisInput
    output_schema = AnalysisOutput
    allowed_tools: set[str] = {"calculator", "time_date", "database_query"}
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    failure_behavior: FailureBehavior = "degrade"

    def __init__(
        self,
        llm_gateway: LLMGateway,
        model_router: ModelRouter,
        tool_registry: ToolRegistry,
    ) -> None:
        self.llm_gateway = llm_gateway
        self.model_router = model_router
        self.tool_registry = tool_registry

    async def _maybe_run_tool(
        self, task: str, state: WorkflowState, errors: list[str]
    ) -> list[dict[str, Any]]:
        tool_name: str | None = None
        raw_args: dict[str, Any] = {}

        math_match = _MATH_EXPR_RE.search(task)
        if math_match:
            tool_name = "calculator"
            raw_args = {"expression": math_match.group(1)}
        elif _TIME_KEYWORDS_RE.search(task):
            tool_name = "time_date"
            raw_args = {"timezone_name": "UTC"}
        elif _DB_KEYWORDS_RE.search(task):
            tool_name = "database_query"
            raw_args = {"sql": "SELECT service_name, uptime_target_pct FROM service_slas"}

        if tool_name is None:
            return []

        self.check_tool_permission(tool_name)
        ctx = ToolContext(
            user_id=state.get("user_id", "anonymous"),
            role=cast(Role, state.get("role", "USER")),
            request_id=state.get("request_id", "no-req-id"),
        )
        try:
            res = await self.tool_registry.execute(
                tool_name=tool_name, raw_arguments=raw_args, context=ctx
            )
            if not res.success and res.error:
                errors.append(res.error)
            return [res.model_dump()]
        except Exception as exc:
            errors.append(str(exc))
            return [{"tool_name": tool_name, "success": False, "output": None, "error": str(exc)}]

    async def execute(self, state: WorkflowState) -> dict[str, Any]:
        role = cast(Role, state.get("role", "USER"))
        self.check_role_permission(role)

        parsed_in = AnalysisInput(
            task=state.get("task", ""),
            retrieved_documents=list(state.get("retrieved_documents", [])),
        )
        errors = list(state.get("errors", []))
        tool_results = await self._maybe_run_tool(parsed_in.task, state, errors)

        # If neither evidence nor successful tool output exists, abstain safely without hallucinating
        successful_tools = [t for t in tool_results if t.get("success")]
        if not parsed_in.retrieved_documents and not successful_tools:
            if errors:
                draft = f"Unable to complete analysis due to error: {'; '.join(errors)}"
            else:
                draft = (
                    "No verified supporting evidence was found in the authorized knowledge base "
                    "to answer this request."
                )
            return {
                "tool_results": tool_results,
                "answer": draft,
                "messages": [{"role": "assistant", "content": draft}],
                "errors": errors,
                "metadata": self.append_trace(state, self.name),
            }

        evidence_lines: list[str] = []
        for idx, doc in enumerate(parsed_in.retrieved_documents, start=1):
            clean_snippet, _ = sanitize_untrusted_text(str(doc.get("snippet", "")))
            evidence_lines.append(
                f"[{idx}] (Source: {doc.get('source')} | Section: {doc.get('section')})\n"
                f"{clean_snippet}"
            )
        tool_lines = [f"[Tool: {t.get('tool_name')}] {t.get('output')}" for t in successful_tools]
        prompt_sections: list[str] = []
        if evidence_lines:
            prompt_sections.append("Evidence:\n" + "\n\n".join(evidence_lines))
        if tool_lines:
            prompt_sections.append("Tool Outputs:\n" + "\n".join(tool_lines))
        prompt_sections.append(f"Question:\n{parsed_in.task}")

        decision = self.model_router.route(
            RoutingContext(
                prompt="\n\n".join(prompt_sections),
                task_type="analysis",
                required_capability="reasoning",
                available_providers=set(self.llm_gateway.providers.keys()),
            )
        )

        draft_answer = ""
        try:
            llm_res = await self.llm_gateway.generate(
                prompt="\n\n".join(prompt_sections),
                model=decision.model_id,
                provider=decision.provider,
                system_prompt=(
                    "You are an enterprise Analysis Agent. Synthesize a concise, accurate answer "
                    "using ONLY the provided Evidence and Tool Outputs. Cite evidence as [1], [2]."
                ),
                temperature=0.2,
                request_id=state.get("request_id"),
            )
            draft_answer = llm_res.content
        except Exception as exc:
            if self.failure_behavior == "raise":
                raise
            errors.append(f"AnalysisAgent generation failed: {exc}")
            draft_answer = f"Analysis failed: {exc}"

        out = AnalysisOutput(
            draft_answer=draft_answer,
            tool_results=tool_results,
            used_model=decision.model_id,
        )
        return {
            "selected_model": out.used_model,
            "selected_provider": decision.provider,
            "tool_results": out.tool_results,
            "answer": out.draft_answer,
            "messages": [{"role": "assistant", "content": out.draft_answer}],
            "errors": errors,
            "metadata": self.append_trace(state, self.name),
        }
