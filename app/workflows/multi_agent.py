"""
Phase 9 Multi-Agent Orchestrator using LangGraph StateGraph.

Orchestrates five specialized agents with explicit responsibilities, I/O contracts,
tool whitelists, RBAC checks, and bounded critic retry:
    START -> research_agent -> retrieval_agent -> analysis_agent -> critic_agent
        -> (retry: retrieval_agent | pass/exhausted: finalizer_agent) -> END
"""

from typing import Literal, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents.analysis import AnalysisAgent
from app.agents.base import AgentSpec
from app.agents.critic import CriticAgent
from app.agents.finalizer import FinalizerAgent
from app.agents.research import ResearchAgent
from app.agents.retrieval import RetrievalAgent
from app.observability.tracing import get_tracer
from app.security.guardrails import GuardrailEngine, get_guardrail_engine
from app.tools.base import Role
from app.workflows.state import WorkflowState


class MultiAgentOrchestrator:
    """LangGraph coordinator binding Research, Retrieval, Analysis, Critic, and Finalizer agents."""

    def __init__(
        self,
        research_agent: ResearchAgent,
        retrieval_agent: RetrievalAgent,
        analysis_agent: AnalysisAgent,
        critic_agent: CriticAgent,
        finalizer_agent: FinalizerAgent,
        guardrail_engine: GuardrailEngine | None = None,
    ) -> None:
        self.research_agent = research_agent
        self.retrieval_agent = retrieval_agent
        self.analysis_agent = analysis_agent
        self.critic_agent = critic_agent
        self.finalizer_agent = finalizer_agent
        self.guardrail_engine = guardrail_engine or get_guardrail_engine()
        self._agents = [
            self.research_agent,
            self.retrieval_agent,
            self.analysis_agent,
            self.critic_agent,
            self.finalizer_agent,
        ]
        self.checkpointer = MemorySaver()
        self.graph = self._compile_graph()

    @staticmethod
    def _route_after_critic(state: WorkflowState) -> Literal["retry", "finalizer"]:
        critic = state.get("critic_result", {})
        errors = state.get("errors", [])
        docs = state.get("retrieved_documents", [])
        max_retries = state.get("max_retries", 0)
        meta = state.get("metadata", {})
        executed: list[str] = list(meta.get("executed_nodes", []))
        retrieval_runs = executed.count("retrieval_agent")

        if (
            critic.get("verdict") == "FAIL"
            and docs
            and not errors
            and retrieval_runs <= max_retries
        ):
            return "retry"
        return "finalizer"

    def _compile_graph(self) -> CompiledStateGraph:
        builder = StateGraph(WorkflowState)
        builder.add_node("research_agent", self.research_agent.execute)
        builder.add_node("retrieval_agent", self.retrieval_agent.execute)
        builder.add_node("analysis_agent", self.analysis_agent.execute)
        builder.add_node("critic_agent", self.critic_agent.execute)
        builder.add_node("finalizer_agent", self.finalizer_agent.execute)

        builder.add_edge(START, "research_agent")
        builder.add_edge("research_agent", "retrieval_agent")
        builder.add_edge("retrieval_agent", "analysis_agent")
        builder.add_edge("analysis_agent", "critic_agent")
        builder.add_conditional_edges(
            "critic_agent",
            self._route_after_critic,
            {
                "retry": "retrieval_agent",
                "finalizer": "finalizer_agent",
            },
        )
        builder.add_edge("finalizer_agent", END)
        return builder.compile(checkpointer=self.checkpointer)

    def list_agent_specs(self) -> list[AgentSpec]:
        """Return formal specifications for all registered agents in execution order."""
        return [agent.spec() for agent in self._agents]

    def draw_mermaid(self) -> str:
        """Render the multi-agent orchestration graph as Mermaid syntax."""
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
        """Execute the 5-agent LangGraph pipeline and return the final state."""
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
            "selected_workflow": "rag_policy",
            "messages": [{"role": "user", "content": task}],
            "retrieved_documents": [],
            "tool_results": [],
            "answer": "",
            "critic_result": {},
            "retry_count": 0,
            "max_retries": max_retries,
            "errors": [],
            "metadata": {"executed_nodes": []},
        }
        config: RunnableConfig = {"configurable": {"thread_id": request_id}}
        with get_tracer().start_span(
            "multi_agent.run",
            attributes={"role": role, "tenant_id": tenant_id, "request_id": request_id},
        ) as span:
            raw_final = await self.graph.ainvoke(initial_state, config=config)
            final_state = cast(WorkflowState, dict(raw_final))
            span.set_attribute(
                "verified", bool(final_state.get("metadata", {}).get("verified", False))
            )
        final_state["answer"] = self.guardrail_engine.sanitize_output(
            final_state.get("answer", ""),
            request_id=request_id,
            user_id=user_id,
            role=role,
            tenant_id=tenant_id,
        ).sanitized_text
        return final_state
