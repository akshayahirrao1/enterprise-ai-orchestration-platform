# ADR-005: RabbitMQ for Asynchronous Task Queuing and Worker Coordination

## Status
Accepted

## Context
Certain enterprise AI workflows cannot complete within the standard HTTP request-response timeout window (typically 30-60 seconds). Examples include:
1. Multi-step autonomous research across dozens of web or document sources.
2. Ingestion, chunking, and embedding of large document corpora.
3. Automated regression evaluation runs over extensive benchmark datasets.

Running these workloads synchronously inside FastAPI web workers would block ASGI worker threads, saturate connection pools, and result in HTTP 504 Gateway Timeouts.

## Decision
We select **RabbitMQ** (via **aio-pika** in Python) as the message broker for asynchronous job queuing, backpressure regulation, and decoupled worker distribution.

## Alternatives Considered
1. **FastAPI `BackgroundTasks`**:
   - *Why rejected*: `BackgroundTasks` runs in-memory within the same process. If the web container crashes, restarts, or scales down during deployment, all queued or executing background jobs are permanently lost. Furthermore, CPU-heavy agent loops compete directly with web traffic for CPU cycles.
2. **Redis-based Queues (Celery / RQ)**:
   - *Why rejected*: While Redis can serve as a broker, RabbitMQ is purpose-built for enterprise messaging. RabbitMQ provides native AMQP routing, durable message persistence, configurable consumer prefetch (crucial for controlling memory usage during heavy LLM/embedding workloads), explicit message acknowledgments (ACK/NACK), and native Dead-Letter Exchanges (DLX) for failed tasks.
3. **Apache Kafka**:
   - *Why rejected*: Kafka is designed for high-throughput distributed event streaming and log aggregation. Our use case is discrete task distribution (work queue pattern), where individual job acknowledgment, dead-letter re-routing, and consumer prefetch are primary requirements. Kafka introduces excessive operational complexity (ZooKeeper/KRaft, partition management) without matching the work-queue semantics of AMQP.

## Consequences
### Positive:
- **Resilience & Reliability**: Messages survive application crashes with durable queues and persistent delivery modes.
- **Backpressure Management**: `prefetch_count` enables workers to pull tasks only when they have capacity, avoiding memory crashes during batch document processing.
- **Decoupled Scaling**: Web ingress and background AI workers can be scaled independently based on CPU/GPU demand.
- **Dead-Letter Handling**: Tasks that fail repeatedly are automatically routed to a dead-letter queue for forensic debugging without blocking subsequent jobs.

### Trade-offs & Mitigations:
- **Operational Footprint**: Requires running and monitoring an Erlang-based RabbitMQ daemon.
- *Mitigation*: Packaged as a standard service within Docker Compose for local development and readily available as managed services (e.g., AWS Amazon MQ, CloudAMQP) in production.
