# ADR-003: PostgreSQL for Relational Persistence, Auditability, and Workflow History

## Status
Accepted

## Context
An enterprise AI platform requires a durable, ACID-compliant relational data store to maintain:
1. User accounts, API keys, and RBAC roles.
2. Complete execution history (request IDs, prompt inputs, model outputs, tool parameters, latencies).
3. LangGraph workflow checkpoints for multi-step resilience.
4. Continuous evaluation benchmark scores and drift tracking.
5. Strict audit compliance for enterprise governance.

## Decision
We select **PostgreSQL** (with **asyncpg** and **SQLAlchemy 2.0 Async**) as the primary relational database.

## Alternatives Considered
1. **MongoDB / Document Store**:
   - *Why rejected*: While document stores offer flexible schemas for arbitrary LLM JSON dumps, enterprise AI governance demands strict relational integrity, referential constraints (e.g. tying tool calls strictly to request IDs and authenticated users), and robust transactional guarantees for billing, quotas, and audit events.
2. **SQLite**:
   - *Why rejected*: Excellent for embedded testing, but lacks native concurrency for multi-worker production deployments and does not support distributed connection pooling.
3. **Pure Cloud-Managed DBs (DynamoDB / CosmosDB)**:
   - *Why rejected*: Introduces cloud vendor lock-in. PostgreSQL can be run uniformly in local Docker, on-premises bare metal, or managed cloud services (AWS RDS, GCP Cloud SQL, Azure Database for PostgreSQL).

## Consequences
### Positive:
- **ACID Compliance**: Ensures zero data loss for critical business transactions and audit records.
- **Native JSONB Support**: PostgreSQL's `JSONB` column type combines structured relational schemas with schemaless flexibility for LLM raw inputs, token usage payloads, and tool execution parameters.
- **Alembic Migrations**: Fully auditable, version-controlled database schema evolution.
- **Ecosystem Maturity**: Supported by every major enterprise monitoring, backup, and compliance tool.

### Trade-offs & Mitigations:
- **Connection Overhead**: Async database connections require careful pool management under high concurrency.
- *Mitigation*: Configure connection pooling via SQLAlchemy's `AsyncEngine` with bounded `pool_size` and `max_overflow`, combined with PgBouncer if scaling horizontally.
