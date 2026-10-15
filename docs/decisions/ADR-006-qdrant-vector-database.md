# ADR-006: Qdrant as the Dedicated Vector Database for Hybrid Search

## Status
Accepted

## Context
A production RAG (Retrieval-Augmented Generation) subsystem requires low-latency vector similarity search, rich payload filtering (e.g. scoping retrieval strictly by tenant, department, security clearance, or document date), and support for hybrid search (dense semantic embeddings + sparse lexical keywords).

The vector database must be deployable locally (for zero-cost development and privacy-sensitive on-prem environments) and horizontally scalable in production cloud infrastructure.

## Decision
We select **Qdrant** as the primary vector search engine.

## Alternatives Considered
1. **PostgreSQL with `pgvector`**:
   - *Why rejected*: `pgvector` is convenient for small-scale applications, but at enterprise scale, vector indexing (HNSW) and query execution compete directly with transactional relational queries (OLTP) for RAM and CPU. Furthermore, pgvector lacks native, high-performance sparse-dense hybrid search and out-of-the-box payload filtering optimization found in specialized vector engines.
2. **Chroma**:
   - *Why rejected*: Excellent for lightweight prototyping, but historically less mature for high-concurrency production deployments, clustering, and granular tenant isolation compared to Rust-based engines.
3. **Pinecone**:
   - *Why rejected*: Proprietary cloud-only service with no self-hosted option. Violates our requirement for local-first, zero-cost developer setups and on-premise enterprise deployment capabilities.
4. **Milvus**:
   - *Why rejected*: High operational overhead. Running a distributed Milvus cluster requires coordinating multiple dependent components (etcd, MinIO, Pulsar/Kafka), which is excessively complex for our target architecture.

## Consequences
### Positive:
- **Rust Engine Performance**: Qdrant is written in Rust, delivering ultra-low query latency and efficient memory utilization.
- **Payload-Aware Filtering**: Enables complex boolean filters (e.g., `user_role IN ['ENGINEER'] AND tenant_id == 'acme'`) directly during the nearest-neighbor search, preventing post-retrieval authorization leaks.
- **Hybrid Search**: Native support for sparse and dense vector representations within a single unified API.
- **Deployment Flexibility**: Available as a single lightweight Docker container for local dev, an in-memory mode for automated unit tests, and a distributed cluster for production.

### Trade-offs & Mitigations:
- **Separate Data Store**: Introduces an additional service alongside PostgreSQL.
- *Mitigation*: PostgreSQL remains the authoritative source of truth; vector records store reference IDs and chunk payloads, keeping vector storage cleanly synchronized via transactional hooks.
