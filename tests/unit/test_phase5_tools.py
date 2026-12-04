"""
Unit and security tests for Phase 5 Tool Registry, RBAC permissions,
sandboxing, timeouts, error behavior, and HTTP API endpoints.
"""

import asyncio
from pathlib import Path

import pytest
from httpx import AsyncClient
from pydantic import BaseModel

from app.exceptions.handlers import (
    ToolNotFoundError,
    ToolPermissionError,
    ToolTimeoutError,
    ToolValidationError,
)
from app.tools import ToolContext, ToolRegistry, create_default_tool_registry
from app.tools.base import BaseTool, ErrorBehavior, Role


class _SlowInput(BaseModel):
    delay: float = 0.2


class _SlowOutput(BaseModel):
    done: bool


class _SlowTool(BaseTool):
    name = "slow_tool"
    description = "Test tool simulating timeouts"
    input_schema = _SlowInput
    output_schema = _SlowOutput
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER"}
    timeout_seconds = 0.05

    def __init__(self, error_behavior: ErrorBehavior = "return_error") -> None:
        self.error_behavior = error_behavior

    async def run(self, validated_input: BaseModel, context: ToolContext) -> _SlowOutput:
        assert isinstance(validated_input, _SlowInput)
        await asyncio.sleep(validated_input.delay)
        return _SlowOutput(done=True)


def test_registry_lists_tools_filtered_by_role():
    """Verify role-based discovery hides unauthorized tools from USER and READ_ONLY."""
    registry = create_default_tool_registry()

    admin_tools = {t.name for t in registry.list_tools(role="ADMIN")}
    engineer_tools = {t.name for t in registry.list_tools(role="ENGINEER")}
    user_tools = {t.name for t in registry.list_tools(role="USER")}
    readonly_tools = {t.name for t in registry.list_tools(role="READ_ONLY")}

    assert admin_tools == {
        "calculator",
        "database_query",
        "file_search",
        "internal_doc_search",
        "time_date",
    }
    assert engineer_tools == admin_tools
    assert "database_query" not in user_tools
    assert user_tools == {"calculator", "file_search", "internal_doc_search", "time_date"}
    assert readonly_tools == {"calculator", "internal_doc_search", "time_date"}


@pytest.mark.asyncio
async def test_calculator_tool_execution_and_injection_defense():
    """Verify safe AST math evaluation and rejection of code execution or DoS payloads."""
    registry = create_default_tool_registry()
    ctx = ToolContext(user_id="sarah", role="USER", request_id="req-calc-1")

    res = await registry.execute(
        "calculator", {"expression": "(120 * 1.5) + sqrt(16)"}, context=ctx
    )
    assert res.success is True
    assert res.output == {"expression": "(120 * 1.5) + sqrt(16)", "result": 184.0}

    # Code injection must fail safely via return_error
    bad_exec = await registry.execute(
        "calculator", {"expression": "__import__('os').system('echo pwn')"}, context=ctx
    )
    assert bad_exec.success is False
    assert bad_exec.error is not None

    # Giant exponent DoS must be blocked
    dos_res = await registry.execute("calculator", {"expression": "10 ** 10000"}, context=ctx)
    assert dos_res.success is False
    assert "limit" in (dos_res.error or "").lower()

    # Division by zero must be blocked
    div_zero = await registry.execute("calculator", {"expression": "10 / 0"}, context=ctx)
    assert div_zero.success is False
    assert "zero" in (div_zero.error or "").lower()


@pytest.mark.asyncio
async def test_time_date_tool():
    """Verify TimeDateTool returns UTC/offset timestamps and handles invalid zones."""
    registry = create_default_tool_registry()
    ctx = ToolContext(user_id="sarah", role="USER", request_id="req-time-1")

    utc_res = await registry.execute("time_date", {"timezone_name": "UTC"}, context=ctx)
    assert utc_res.success is True
    assert utc_res.output is not None
    assert utc_res.output["timezone"] == "UTC"

    ist_res = await registry.execute("time_date", {"timezone_name": "UTC+05:30"}, context=ctx)
    assert ist_res.success is True
    assert ist_res.output is not None
    assert ist_res.output["timezone"] == "UTC+05:30"
    assert len(ist_res.output["date"]) == 10

    bad = await registry.execute("time_date", {"timezone_name": "Mars/Olympus"}, context=ctx)
    assert bad.success is False
    assert "Unknown timezone" in (bad.error or "")


@pytest.mark.asyncio
async def test_file_search_tool_and_path_traversal_defense(tmp_path: Path):
    """Verify FileSearchTool searches sandboxed files and blocks ../ traversal."""
    allowed_dir = tmp_path / "workspace_docs"
    allowed_dir.mkdir()
    (allowed_dir / "policy.md").write_text("Maternity leave is 16 weeks.", encoding="utf-8")
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET_PASSWORD", encoding="utf-8")

    registry = create_default_tool_registry(file_search_root=allowed_dir, docs_dir=allowed_dir)
    ctx = ToolContext(user_id="sarah", role="USER", request_id="req-fs-1")

    ok = await registry.execute("file_search", {"query": "maternity"}, context=ctx)
    assert ok.success is True
    assert ok.output is not None
    assert ok.output["total_matches"] == 1
    assert ok.output["matches"][0]["path"] == "policy.md"

    # Attempt path traversal escape
    escape = await registry.execute(
        "file_search", {"query": "TOP_SECRET", "subdirectory": ".."}, context=ctx
    )
    assert escape.success is False
    assert "traversal" in (escape.error or "").lower()


@pytest.mark.asyncio
async def test_internal_doc_search_tool():
    """Verify InternalDocSearchTool retrieves relevant snippets from docs/."""
    registry = create_default_tool_registry()
    ctx = ToolContext(user_id="sarah", role="READ_ONLY", request_id="req-doc-1")

    res = await registry.execute("internal_doc_search", {"query": "Qdrant vector"}, context=ctx)
    assert res.success is True
    assert res.output is not None
    assert len(res.output["hits"]) >= 1
    assert any("qdrant" in hit["snippet"].lower() for hit in res.output["hits"])


@pytest.mark.asyncio
async def test_database_query_rbac_and_sql_injection_defense():
    """Verify DatabaseQueryTool enforces RBAC and rejects non-SELECT SQL."""
    registry = create_default_tool_registry()

    # USER role must be blocked with ToolPermissionError
    user_ctx = ToolContext(user_id="sarah", role="USER", request_id="req-db-user")
    with pytest.raises(ToolPermissionError):
        await registry.execute(
            "database_query",
            {"sql": "SELECT employee_id, full_name FROM employees"},
            context=user_ctx,
        )

    # ENGINEER role succeeds on SELECT
    eng_ctx = ToolContext(user_id="david", role="ENGINEER", request_id="req-db-eng")
    ok = await registry.execute(
        "database_query",
        {"sql": "SELECT employee_id, full_name FROM employees ORDER BY employee_id"},
        context=eng_ctx,
    )
    assert ok.success is True
    assert ok.output is not None
    assert ok.output["row_count"] == 3

    # Mutation / multi-statement SQL injection blocked even for ADMIN
    admin_ctx = ToolContext(user_id="elena", role="ADMIN", request_id="req-db-admin")
    drop_res = await registry.execute(
        "database_query",
        {"sql": "DROP TABLE employees"},
        context=admin_ctx,
    )
    assert drop_res.success is False
    assert "select" in (drop_res.error or "").lower()

    stacked_res = await registry.execute(
        "database_query",
        {"sql": "SELECT * FROM employees; DELETE FROM employees"},
        context=admin_ctx,
    )
    assert stacked_res.success is False
    assert "multiple" in (stacked_res.error or "").lower()


@pytest.mark.asyncio
async def test_tool_timeout_and_error_behavior_modes():
    """Verify timeout handling under both return_error and raise modes."""
    ctx = ToolContext(user_id="david", role="ENGINEER", request_id="req-timeout")

    reg_return = ToolRegistry()
    reg_return.register(_SlowTool(error_behavior="return_error"))
    res = await reg_return.execute("slow_tool", {"delay": 0.2}, context=ctx)
    assert res.success is False
    assert "timed out" in (res.error or "").lower()

    reg_raise = ToolRegistry()
    reg_raise.register(_SlowTool(error_behavior="raise"))
    with pytest.raises(ToolTimeoutError):
        await reg_raise.execute("slow_tool", {"delay": 0.2}, context=ctx)


@pytest.mark.asyncio
async def test_registry_missing_tool_and_validation_errors():
    """Verify ToolNotFoundError and ToolValidationError for unknown tools or bad input."""
    registry = create_default_tool_registry()
    ctx = ToolContext(user_id="david", role="ENGINEER", request_id="req-err")

    with pytest.raises(ToolNotFoundError):
        await registry.execute("nonexistent_tool", {}, context=ctx)

    with pytest.raises(ToolValidationError):
        await registry.execute("calculator", {}, context=ctx)


@pytest.mark.asyncio
async def test_tools_api_endpoints_end_to_end(async_client: AsyncClient):
    """Verify GET /api/v1/tools and POST /api/v1/tools/{name}/execute HTTP semantics."""
    # 1. List tools as USER -> database_query excluded
    list_user = await async_client.get("/api/v1/tools", headers={"X-User-Role": "USER"})
    assert list_user.status_code == 200
    names_user = {t["name"] for t in list_user.json()["tools"]}
    assert "calculator" in names_user
    assert "database_query" not in names_user

    # 2. Execute calculator as USER -> 200 OK
    calc_resp = await async_client.post(
        "/api/v1/tools/calculator/execute",
        headers={"X-User-Role": "USER", "X-User-ID": "sarah"},
        json={"arguments": {"expression": "25 * 4"}},
    )
    assert calc_resp.status_code == 200
    assert calc_resp.json()["output"]["result"] == 100.0

    # 3. Execute database_query as USER -> 403 Forbidden
    forbidden = await async_client.post(
        "/api/v1/tools/database_query/execute",
        headers={"X-User-Role": "USER", "X-User-ID": "sarah"},
        json={"arguments": {"sql": "SELECT * FROM employees"}},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"] == "ToolPermissionError"

    # 4. Execute database_query as ENGINEER -> 200 OK
    allowed = await async_client.post(
        "/api/v1/tools/database_query/execute",
        headers={"X-User-Role": "ENGINEER", "X-User-ID": "david"},
        json={"arguments": {"sql": "SELECT service_name, uptime_target_pct FROM service_slas"}},
    )
    assert allowed.status_code == 200
    assert allowed.json()["output"]["row_count"] == 2

    # 5. Unknown tool -> 404 Not Found
    missing = await async_client.post(
        "/api/v1/tools/missing_tool/execute",
        headers={"X-User-Role": "ADMIN"},
        json={"arguments": {}},
    )
    assert missing.status_code == 404
