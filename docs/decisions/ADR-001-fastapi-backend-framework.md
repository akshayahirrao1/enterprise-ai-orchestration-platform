# ADR-001: FastAPI for Backend Ingress and API Layer

## Status
Accepted

## Context
The Enterprise AI Orchestration Platform requires a high-performance, asynchronous web framework capable of handling concurrent client requests, streaming responses (Server-Sent Events / WebSockets) from LLMs, robust OpenAPI documentation, and strict request/response data validation.

The system will interact with local and remote LLMs, databases, caches, and message brokers via non-blocking I/O. Blocking the event loop would degrade throughput across concurrent agent queries.

## Decision
We choose **FastAPI** (running on **Uvicorn** / Starlette with **Pydantic v2**) as the core backend web API framework.

## Alternatives Considered
1. **Flask**:
   - *Why rejected*: Flask is historically synchronous. While recent versions offer async route support, its ecosystem and extensions (e.g. Flask-SQLAlchemy, Flask-Login) remain predominantly synchronous and lack native, high-performance Pydantic schema validation.
2. **Django / Django REST Framework**:
   - *Why rejected*: Highly monolithic with unnecessary ORM/admin overhead for a modern AI microservice. Async support across ORM and middleware is still maturing compared to native ASGI frameworks.
3. **Node.js (Express / NestJS) or Go (Gin / Fiber)**:
   - *Why rejected*: The modern AI, LLM, agent, and evaluation ecosystem (LangGraph, SentenceTransformers, Qdrant Python SDK, PyTest eval suites) is overwhelmingly Python-native. Choosing a non-Python API framework would necessitate complex inter-process communication (gRPC/IPC) or split the team across multiple runtimes without substantial benefit.

## Consequences
### Positive:
- **Async First**: Native `async`/`await` support across all endpoint handlers, perfectly matching network-bound LLM streaming and remote tool execution.
- **Data Validation**: Pydantic v2 provides compiled Rust-speed validation, automatic OpenAPI / Swagger generation, and strict serialization.
- **Dependency Injection**: FastAPI's built-in `Depends` mechanism enables clean, testable injection of authentication contexts, database sessions, and service clients.

### Trade-offs & Mitigations:
- **CPU-bound Tasks**: Heavy CPU operations (e.g., local embedding generation or parsing massive PDFs) can block the ASGI event loop if run in-process.
- *Mitigation*: Offload CPU-heavy operations to background worker threads (`asyncio.to_thread`) or asynchronous worker queues via RabbitMQ.
