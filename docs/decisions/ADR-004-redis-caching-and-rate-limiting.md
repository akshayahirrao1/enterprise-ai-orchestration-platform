# ADR-004: Redis for Low-Latency Caching, Rate Limiting, and Distributed State

## Status
Accepted

## Context
LLM inference and hybrid vector retrieval are computationally intensive and high-latency operations (typically taking hundreds of milliseconds to several seconds). Enterprise workloads frequently exhibit repeated queries (e.g., standard policy inquiries, identical tool lookups, duplicate embeddings).

Additionally, API endpoints require global, atomic rate-limiting to prevent resource exhaustion, denial of service, and runaway LLM budget consumption across scaled container replicas.

## Decision
We select **Redis** as the dedicated in-memory data store for:
1. Exact and semantic response caching.
2. Global sliding-window rate limiting.
3. Ephemeral distributed state and locks.

## Alternatives Considered
1. **In-Memory Python Process Caching (e.g. `functools.lru_cache`, `cachetools`)**:
   - *Why rejected*: In-process memory is isolated to a single worker. When running multiple Uvicorn workers or distributed container replicas behind a load balancer, each worker maintains independent cache states. Memory consumption multiplies, and rate-limiting cannot be uniformly enforced across instances.
2. **Memcached**:
   - *Why rejected*: Memcached is a pure key-value cache lacking complex data structures (hashes, sorted sets, lists) required for sliding-window rate limit counters, atomic Lua script execution, and publish/subscribe coordination.

## Consequences
### Positive:
- **Sub-Millisecond Latency**: Cache hits bypass the LLM gateway entirely, reducing response latency from ~1500ms to <10ms for repeated requests.
- **Atomic Operations**: Redis primitives (`INCR`, `EXPIRE`, sorted sets) and Lua scripting enable rock-solid distributed rate-limiting without race conditions.
- **Resource Savings**: Drastically reduces LLM provider costs and local GPU/CPU compute loads.

### Trade-offs & Mitigations:
- **Volatile State & Memory Constraints**: Redis stores data in RAM; unrestricted caching could lead to Out-Of-Memory (OOM) evictions.
- *Mitigation*: Enforce explicit TTL (Time-To-Live) on all cached keys (default 300 seconds for query results) and configure Redis with an LRU (Least Recently Used) eviction policy (`maxmemory-policy allkeys-lru`).
