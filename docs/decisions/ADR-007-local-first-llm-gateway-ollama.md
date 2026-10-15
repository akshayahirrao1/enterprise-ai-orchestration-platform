# ADR-007: Local-First LLM Gateway with Ollama and Cloud Fallback

## Status
Accepted

## Context
Enterprise AI platforms face strict requirements regarding data sovereignty, privacy, operational costs, and availability. Direct tight coupling of application code to proprietary cloud APIs (e.g., direct `openai` or `anthropic` client calls spread across business logic):
1. Creates catastrophic vendor lock-in.
2. Incurs substantial per-token costs during local development, testing, and continuous integration.
3. Violates compliance rules where proprietary corporate policies or customer PII cannot leave the secure enterprise perimeter.
4. Leaves the system vulnerable when a cloud provider experiences outages or rate-limit throttling.

## Decision
We implement a **Provider-Agnostic LLM Gateway** that:
1. Standardizes all model invocations through a unified contract (`BaseLLMClient`).
2. Adopts a **Local-First** strategy using **Ollama** (e.g. `llama3.2:3b`, `mistral`, `phi3`) for development, privacy-sensitive enterprise environments, and cost-free local benchmarking.
3. Supports pluggable cloud adapters (OpenAI, Anthropic) as optional providers.
4. Integrates automated fallback routing (e.g. Primary Ollama -> Secondary Ollama / Cloud Fallback) and resilient retry policies via Tenacity.
5. Includes a deterministic `MockLLMClient` for lightning-fast, zero-cost CI test execution.

## Alternatives Considered
1. **Direct Cloud-Only SDK Integration (e.g. OpenAI / Anthropic directly in routers)**:
   - *Why rejected*: Precludes offline development, costs money for every test suite run in CI, and exposes enterprise data to external third parties without administrative consent.
2. **Third-Party Commercial Proxies (Portkey, LiteLLM Proxy as external daemon)**:
   - *Why rejected*: Running a separate proxy daemon adds extra infrastructure hops, configuration complexity, and potential points of failure. Implementing our own lightweight, typed gateway inside the application keeps the codebase transparent, zero-dependency, and deeply understandable for AI engineering audits.

## Consequences
### Positive:
- **Zero Cost Development & CI**: Developers can build, evaluate, and test completely offline with local models or deterministic mocks without spending API credits.
- **Provider Interchangeability**: Swapping models (e.g., from Llama 3.2 to Mistral, or from local Ollama to Azure OpenAI) requires changing a configuration string, with zero edits to agents or workflow graphs.
- **Data Privacy**: Sensitive enterprise data remains on-premises when running local model weights.
- **Resilience**: Outages or rate limits on the primary provider trigger seamless failover to fallback models.

### Trade-offs & Mitigations:
- **Local Hardware Requirements**: High-parameter models require adequate RAM/VRAM.
- *Mitigation*: Benchmark and standardize on optimized, quantized compact models (e.g., `llama3.2:1b` and `llama3.2:3b`), and provide the deterministic `MockLLMClient` for machines without local GPUs.
