# ADR-002: LangGraph for Stateful Multi-Agent Workflow Orchestration

## Status
Accepted

## Context
Complex business tasks (e.g. multi-step research, policy retrieval with groundedness verification, code analysis) require cyclical control flow, conditional routing, bounded retry loops, and explicit state checkpointing.

Linear Directed Acyclic Graphs (DAGs) cannot cleanly represent self-healing architectures (where a critic reviews an answer and conditionally routes back to reformulation and re-retrieval). Furthermore, black-box conversational agent frameworks often suffer from unpredictability, runaway tool recursion, and difficulty debugging state transitions.

## Decision
We select **LangGraph** as the platform's workflow orchestration engine.

## Alternatives Considered
1. **Raw LangChain Runnables / Sequential Chains (LCEL)**:
   - *Why rejected*: LCEL is fundamentally a DAG (Directed Acyclic Graph). Implementing loops, conditional backtracking, and self-healing requires ad-hoc recursion or external state managers, making the flow brittle and hard to inspect.
2. **CrewAI**:
   - *Why rejected*: CrewAI abstracts agent interaction behind high-level, opinionated roles and processes. It provides limited granular control over exact graph node transitions, intermediate state mutations, and custom retry policies required for enterprise compliance.
3. **AutoGen**:
   - *Why rejected*: AutoGen's conversational multi-agent paradigm relies heavily on open-ended LLM-to-LLM chatter. This leads to high token consumption, unpredictable convergence times, and difficulty bounding execution deterministic latencies.
4. **Custom Hand-Rolled State Machine**:
   - *Why rejected*: While feasible, writing state checkpointing, graph visualization, asynchronous node execution, and sub-graph composition from scratch diverts focus from core business logic.

## Consequences
### Positive:
- **Cyclical Graph Support**: Enables self-healing loops (e.g., Critic -> Fail -> Reformulate -> Retrieve -> Synthesize -> Critic).
- **Explicit, Typed State**: Graph state is modeled as a strongly typed schema (`TypedDict` or Pydantic model), ensuring every node receives and outputs deterministic fields.
- **Persistence & Checkpointing**: LangGraph natively supports state persistence (PostgreSQL / Redis), allowing workflows to pause for human-in-the-loop approvals or resume after crashes.
- **Controlled Autonomy**: Explicit transition edges and iteration guards prevent infinite recursive loops.

### Trade-offs & Mitigations:
- **Learning Curve**: Team members must understand graph-based computational concepts (nodes, conditional edges, state reducers).
- *Mitigation*: Establish strict architectural patterns with standardized base nodes and clear visual documentation.
