"""
Read-Only Database Query Tool with strict RBAC and SQL injection defenses.
"""

import re
import sqlite3
from typing import Any

from pydantic import BaseModel, Field

from app.tools.base import BaseTool, ErrorBehavior, Role, ToolContext

_FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|truncate|attach|detach|pragma|vacuum|exec)\b",
    re.IGNORECASE,
)


def _create_seeded_connection() -> sqlite3.Connection:
    """Create an isolated in-memory SQLite database seeded with enterprise sample rows."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE employees (
            employee_id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            department TEXT NOT NULL,
            role TEXT NOT NULL,
            parental_leave_days INTEGER NOT NULL,
            sick_days_remaining INTEGER NOT NULL
        );
        INSERT INTO employees VALUES
            ('emp-001', 'Sarah Chen', 'Marketing', 'USER', 80, 10),
            ('emp-002', 'David Patel', 'Platform Engineering', 'ENGINEER', 80, 12),
            ('emp-003', 'Elena Rostova', 'Security', 'ADMIN', 80, 15);

        CREATE TABLE service_slas (
            service_name TEXT PRIMARY KEY,
            uptime_target_pct REAL NOT NULL,
            p95_latency_ms INTEGER NOT NULL,
            owner_department TEXT NOT NULL
        );
        INSERT INTO service_slas VALUES
            ('ai-orchestrator-api', 99.9, 500, 'Platform Engineering'),
            ('qdrant-vector-search', 99.9, 100, 'Platform Engineering');
        """
    )
    return conn


def _read_only_authorizer(
    action: int,
    arg1: str | None,
    arg2: str | None,
    db_name: str | None,
    trigger_name: str | None,
) -> int:
    """SQLite authorizer permitting only SELECT and READ operations."""
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


class DatabaseQueryInput(BaseModel):
    sql: str = Field(
        ...,
        min_length=6,
        max_length=500,
        description="Read-only SQL SELECT query against approved enterprise tables",
    )
    max_rows: int = Field(default=25, ge=1, le=50)


class DatabaseQueryOutput(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int


class DatabaseQueryTool(BaseTool):
    """Executes restricted, read-only SQL SELECT queries for ADMIN and ENGINEER roles."""

    name = "database_query"
    description = (
        "Execute a read-only SQL SELECT query on enterprise operational tables "
        "(employees, service_slas). Restricted to ADMIN and ENGINEER roles."
    )
    input_schema = DatabaseQueryInput
    output_schema = DatabaseQueryOutput
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER"}
    timeout_seconds = 3.0
    error_behavior: ErrorBehavior = "return_error"

    def _validate_sql(self, sql: str) -> str:
        cleaned = sql.strip().rstrip(";").strip()
        if ";" in cleaned:
            raise ValueError("Multiple SQL statements are forbidden.")
        if not cleaned.lower().startswith("select "):
            raise ValueError("Only read-only SELECT queries are allowed.")
        if _FORBIDDEN_SQL_PATTERN.search(cleaned):
            raise ValueError("Query contains forbidden SQL keywords.")
        return cleaned

    async def run(self, validated_input: BaseModel, context: ToolContext) -> DatabaseQueryOutput:
        assert isinstance(validated_input, DatabaseQueryInput)
        safe_sql = self._validate_sql(validated_input.sql)

        conn = _create_seeded_connection()
        try:
            conn.set_authorizer(_read_only_authorizer)
            cursor = conn.execute(safe_sql)
            columns = [desc[0] for desc in (cursor.description or [])]
            fetched = cursor.fetchmany(validated_input.max_rows)
            rows = [dict(zip(columns, row, strict=False)) for row in fetched]
            return DatabaseQueryOutput(
                columns=columns,
                rows=rows,
                row_count=len(rows),
            )
        finally:
            conn.close()
