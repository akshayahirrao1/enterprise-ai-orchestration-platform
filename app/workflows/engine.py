"""
LangGraph Workflow Engine coordinating stateful execution across classification,
workflow routing, direct/RAG/tool execution, and critic verification.
"""

import re
import time
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.llm.gateway import LLMGateway
from app.observability.tracing import get_tracer
from app.orchestrator.model_router import ModelRouter, RoutingContext, TaskType, classify_task_type
from app.security.guardrails import GuardrailEngine, get_guardrail_engine
from app.services.rag import build_rag_context
from app.tools.base import Role, ToolContext
from app.tools.registry import ToolRegistry
from app.vector.embeddings import BaseEmbedder
from app.vector.hybrid import HybridRetriever
from app.vector.reranker import LexicalCrossReranker
from app.vector.store import BaseVectorStore
from app.workflows.state import WorkflowRoute, WorkflowState

_MATH_EXPR_RE = re.compile(r"(\d+(?:\.\d+)?(?:\s*[+\-*/%]\s*\d+(?:\.\d+)?)+)")
_TIME_KEYWORDS_RE = re.compile(
    r"\b(current\s+time|what\s+time|today'?s?\s+date|utc\s+time)\b", re.I
)
_DB_KEYWORDS_RE = re.compile(r"\b(sql|employees\s+table|service_slas|database\s+query)\b", re.I)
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


def _compute_groundedness(answer: str, evidence_texts: list[str]) -> float:
    """Lightweight claim-overlap groundedness check kept self-contained inside app/."""
    if not answer.strip() or not evidence_texts:
        return 0.0
    ev_tokens = {
        tok for tok in _WORD_RE.findall(" ".join(evidence_texts).lower()) if tok not in _STOPWORDS
    }
    ans_tokens = {tok for tok in _WORD_RE.findall(answer.lower()) if tok not in _STOPWORDS}
    if not ans_tokens or not ev_tokens:
        return 0.0
    overlap = len(ans_tokens & ev_tokens) / len(ans_tokens)
    return round(min(1.0, overlap / 0.55), 4)


def _append_trace(state: WorkflowState, node_name: str) -> dict[str, Any]:
    meta = dict(state.get("metadata", {}))
    executed = list(meta.get("executed_nodes", []))
    executed.append(node_name)
    meta["executed_nodes"] = executed
    return meta


class WorkflowEngine:
    """
    Stateful LangGraph workflow orchestrator implementing:
    START -> classify_task -> select_workflow -> [execute_*] -> critic -> END
    """

    def __init__(
        self,
        llm_gateway: LLMGateway,
        model_router: ModelRouter,
        tool_registry: ToolRegistry,
        embedder: BaseEmbedder,
        vector_store: BaseVectorStore,
        groundedness_threshold: float = 0.75,
        enable_checkpointing: bool = True,
        guardrail_engine: GuardrailEngine | None = None,
    ) -> None:
        self.llm_gateway = llm_gateway
        self.model_router = model_router
        self.tool_registry = tool_registry
        self.retriever = HybridRetriever(vector_store=vector_store, embedder=embedder)
        self.reranker = LexicalCrossReranker()
        self.guardrail_engine = guardrail_engine or get_guardrail_engine()
        self.groundedness_threshold = groundedness_threshold
        self.checkpointer = MemorySaver() if enable_checkpointing else None
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(WorkflowState)

        builder.add_node("classify_task", self._classify_task_node)
        builder.add_node("select_workflow", self._select_workflow_node)
        builder.add_node("execute_direct", self._execute_direct_node)
        builder.add_node("execute_rag", self._execute_rag_node)
        builder.add_node("execute_tools", self._execute_tools_node)
        builder.add_node("critic", self._critic_node)

        builder.add_edge(START, "classify_task")
        builder.add_edge("classify_task", "select_workflow")
        builder.add_conditional_edges(
            "select_workflow",
            self._route_workflow_edge,
            {
                "direct_chat": "execute_direct",
                "rag_policy": "execute_rag",
                "tool_assisted": "execute_tools",
            },
        )
        builder.add_edge("execute_direct", "critic")
        builder.add_edge("execute_rag", "critic")
        builder.add_edge("execute_tools", "critic")
        builder.add_conditional_edges(
            "critic",
            self._critic_edge,
            {
                "end": END,
                "retry": "execute_rag",
            },
        )

        return builder.compile(checkpointer=self.checkpointer)

    async def _classify_task_node(self, state: WorkflowState) -> dict[str, Any]:
        task = state.get("task", "")
        task_type = state.get("task_type") or classify_task_type(task)
        if (
            _MATH_EXPR_RE.search(task)
            or _TIME_KEYWORDS_RE.search(task)
            or _DB_KEYWORDS_RE.search(task)
        ):
            task_type = "tool_assisted"

        decision = self.model_router.route(
            RoutingContext(
                prompt=task,
                task_type=None if task_type == "tool_assisted" else cast(TaskType, task_type),
                required_capability="tools" if task_type == "tool_assisted" else "general",
                available_providers=set(self.llm_gateway.providers.keys()),
            )
        )
        return {
            "task_type": task_type,
            "selected_model": decision.model_id,
            "selected_provider": decision.provider,
            "messages": [{"role": "user", "content": task}],
            "metadata": _append_trace(state, "classify_task"),
        }

    async def _select_workflow_node(self, state: WorkflowState) -> dict[str, Any]:
        task_type = state.get("task_type", "direct_chat")
        if task_type == "tool_assisted":
            route: WorkflowRoute = "tool_assisted"
        elif task_type in ("rag_policy", "research", "analysis"):
            route = "rag_policy"
        else:
            route = "direct_chat"

        return {
            "selected_workflow": route,
            "metadata": _append_trace(state, "select_workflow"),
        }

    @staticmethod
    def _route_workflow_edge(state: WorkflowState) -> str:
        return state.get("selected_workflow", "direct_chat")

    async def _execute_direct_node(self, state: WorkflowState) -> dict[str, Any]:
        task = state.get("task", "")
        errors = list(state.get("errors", []))
        try:
            res = await self.llm_gateway.generate(
                prompt=task,
                model=state.get("selected_model"),
                provider=state.get("selected_provider"),
                request_id=state.get("request_id"),
            )
            answer = res.content
        except Exception as exc:
            errors.append(str(exc))
            answer = f"Workflow execution failed: {exc}"

        return {
            "answer": answer,
            "messages": [{"role": "assistant", "content": answer}],
            "errors": errors,
            "metadata": _append_trace(state, "execute_direct"),
        }

    async def _execute_rag_node(self, state: WorkflowState) -> dict[str, Any]:
        task = state.get("task", "")
        role = cast(Role, state.get("role", "USER"))
        tenant_id = state.get("tenant_id", "default")
        errors = list(state.get("errors", []))

        hits = await self.retriever.retrieve(
            query=task,
            top_k=6,
            mode="hybrid",
            tenant_id=tenant_id,
            role=role,
        )
        if hits:
            hits = await self.reranker.rerank(query=task, candidates=hits, top_k=4)

        if not hits:
            answer = (
                "No verified supporting evidence was found in the authorized knowledge base "
                "to answer this request."
            )
            return {
                "retrieved_documents": [],
                "answer": answer,
                "messages": [{"role": "assistant", "content": answer}],
                "errors": errors,
                "metadata": _append_trace(state, "execute_rag"),
            }

        context_text, included = build_rag_context(hits)
        prompt = f"Evidence:\n{context_text}\n\nQuestion:\n{task}"
        try:
            res = await self.llm_gateway.generate(
                prompt=prompt,
                model=state.get("selected_model"),
                provider=state.get("selected_provider"),
                system_prompt=(
                    "Answer using ONLY the numbered Evidence blocks. Cite sources as [1], [2]."
                ),
                temperature=0.2,
                request_id=state.get("request_id"),
            )
            answer = res.content
        except Exception as exc:
            errors.append(str(exc))
            answer = f"RAG generation failed: {exc}"

        docs_payload = [
            {
                "chunk_id": h.chunk.chunk_id,
                "doc_id": h.chunk.metadata.doc_id,
                "source": h.chunk.metadata.source,
                "section": h.chunk.metadata.section,
                "score": h.score,
                "snippet": h.chunk.text[:240],
            }
            for h in included
        ]
        return {
            "retrieved_documents": docs_payload,
            "answer": answer,
            "messages": [{"role": "assistant", "content": answer}],
            "errors": errors,
            "metadata": _append_trace(state, "execute_rag"),
        }

    async def _execute_tools_node(self, state: WorkflowState) -> dict[str, Any]:
        task = state.get("task", "")
        ctx = ToolContext(
            user_id=state.get("user_id", "anonymous"),
            role=cast(Role, state.get("role", "USER")),
            request_id=state.get("request_id", "no-req-id"),
        )
        tool_results: list[dict[str, Any]] = []
        errors = list(state.get("errors", []))

        math_match = _MATH_EXPR_RE.search(task)
        if math_match:
            tool_name = "calculator"
            raw_args: dict[str, Any] = {"expression": math_match.group(1)}
        elif _TIME_KEYWORDS_RE.search(task):
            tool_name = "time_date"
            raw_args = {"timezone_name": "UTC"}
        else:
            tool_name = "database_query"
            raw_args = {"sql": "SELECT service_name, uptime_target_pct FROM service_slas"}

        try:
            tool_res = await self.tool_registry.execute(
                tool_name=tool_name, raw_arguments=raw_args, context=ctx
            )
            tool_results.append(tool_res.model_dump())
            if tool_res.success:
                synthesis_prompt = (
                    f"Task: {task}\nTool '{tool_name}' output: {tool_res.output}\n"
                    "Provide a concise answer using the tool result."
                )
                llm_res = await self.llm_gateway.generate(
                    prompt=synthesis_prompt,
                    model=state.get("selected_model"),
                    provider=state.get("selected_provider"),
                    request_id=state.get("request_id"),
                )
                answer = llm_res.content
            else:
                errors.append(tool_res.error or "Tool execution failed")
                answer = f"Tool '{tool_name}' could not complete: {tool_res.error}"
        except Exception as exc:
            errors.append(str(exc))
            tool_results.append(
                {
                    "tool_name": tool_name,
                    "success": False,
                    "output": None,
                    "error": str(exc),
                }
            )
            answer = f"Tool '{tool_name}' execution blocked: {exc}"

        return {
            "tool_results": tool_results,
            "answer": answer,
            "messages": [{"role": "assistant", "content": answer}],
            "errors": errors,
            "metadata": _append_trace(state, "execute_tools"),
        }

    async def _critic_node(self, state: WorkflowState) -> dict[str, Any]:
        workflow = state.get("selected_workflow", "direct_chat")
        answer = state.get("answer", "")
        docs = state.get("retrieved_documents", [])
        errors = state.get("errors", [])
        retry_count = state.get("retry_count", 0)
        max_retries = state.get("max_retries", 0)
        critic_result: dict[str, Any]

        if errors:
            critic_result = {"verdict": "FAIL", "score": 0.0, "reason": "; ".join(errors)}
        elif workflow == "rag_policy":
            if not docs:
                critic_result = {
                    "verdict": "PASS",
                    "score": 1.0,
                    "reason": "Safe refusal returned for empty retrieval",
                }
            else:
                score = _compute_groundedness(answer, [d.get("snippet", "") for d in docs])
                passed = score >= self.groundedness_threshold
                critic_result = {
                    "verdict": "PASS" if passed else "FAIL",
                    "score": score,
                    "reason": (
                        "Answer grounded in retrieved documents"
                        if passed
                        else f"Groundedness {score:.2f} below {self.groundedness_threshold}"
                    ),
                }
        else:
            passed = bool(answer.strip())
            critic_result = {
                "verdict": "PASS" if passed else "FAIL",
                "score": 1.0 if passed else 0.0,
                "reason": "Response validated" if passed else "Empty response",
            }

        next_retry = retry_count
        if (
            critic_result["verdict"] == "FAIL"
            and workflow == "rag_policy"
            and docs
            and retry_count < max_retries
        ):
            next_retry = retry_count + 1

        return {
            "critic_result": critic_result,
            "retry_count": next_retry,
            "metadata": _append_trace(state, "critic"),
        }

    @staticmethod
    def _critic_edge(state: WorkflowState) -> str:
        critic = state.get("critic_result", {})
        if (
            critic.get("verdict") == "FAIL"
            and state.get("selected_workflow") == "rag_policy"
            and state.get("retrieved_documents")
            and state.get("retry_count", 0) <= state.get("max_retries", 0)
        ):
            # Only retry if critic_node actually incremented retry_count for another pass
            meta = state.get("metadata", {})
            executed = meta.get("executed_nodes", [])
            rag_runs = sum(1 for n in executed if n == "execute_rag")
            if rag_runs <= state.get("max_retries", 0):
                return "retry"
        return "end"

    def draw_mermaid(self) -> str:
        """Return a Mermaid diagram of the compiled LangGraph topology."""
        return str(self.graph.get_graph().draw_mermaid())

    async def run(
        self,
        task: str,
        request_id: str,
        user_id: str = "anonymous",
        role: Role = "USER",
        tenant_id: str = "default",
        max_retries: int = 1,
    ) -> WorkflowState:
        """Invoke the compiled LangGraph workflow and return final state with timing."""
        t0 = time.perf_counter()
        self.guardrail_engine.validate_input(
            task,
            request_id=request_id,
            user_id=user_id,
            role=role,
            tenant_id=tenant_id,
        )
        initial_state: WorkflowState = {
            "request_id": request_id,
            "user_id": user_id,
            "role": role,
            "tenant_id": tenant_id,
            "task": task,
            "messages": [],
            "retrieved_documents": [],
            "tool_results": [],
            "errors": [],
            "retry_count": 0,
            "max_retries": max(0, max_retries),
            "metadata": {"executed_nodes": []},
        }
        config: RunnableConfig = {"configurable": {"thread_id": request_id}}
        with get_tracer().start_span(
            "workflow.run",
            attributes={"role": role, "tenant_id": tenant_id, "request_id": request_id},
        ) as span:
            raw_final = await self.graph.ainvoke(initial_state, config=config)
            final_state = cast(WorkflowState, dict(raw_final))
            span.set_attribute("selected_workflow", final_state.get("selected_workflow", "unknown"))
        final_state["answer"] = self.guardrail_engine.sanitize_output(
            final_state.get("answer", ""),
            request_id=request_id,
            user_id=user_id,
            role=role,
            tenant_id=tenant_id,
        ).sanitized_text
        meta = dict(final_state.get("metadata", {}))
        meta["duration_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        final_state["metadata"] = meta
        return final_state
