from functools import lru_cache
from pathlib import Path

from app.tools.base import (
    BaseTool,
    ErrorBehavior,
    Role,
    ToolContext,
    ToolDefinitionSchema,
    ToolExecutionResult,
)
from app.tools.builtin import (
    CalculatorTool,
    DatabaseQueryTool,
    FileSearchTool,
    InternalDocSearchTool,
    TimeDateTool,
)
from app.tools.registry import ToolRegistry

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def create_default_tool_registry(
    file_search_root: Path | None = None,
    docs_dir: Path | None = None,
) -> ToolRegistry:
    """Create a ToolRegistry populated with the 5 standard enterprise tools."""
    resolved_docs = (docs_dir or (_REPO_ROOT / "docs")).resolve()
    resolved_files = (file_search_root or resolved_docs).resolve()

    registry = ToolRegistry()
    registry.register(CalculatorTool())
    registry.register(TimeDateTool())
    registry.register(FileSearchTool(root_dir=resolved_files))
    registry.register(InternalDocSearchTool(docs_dir=resolved_docs))
    registry.register(DatabaseQueryTool())
    return registry


@lru_cache(maxsize=1)
def get_tool_registry() -> ToolRegistry:
    """Return cached singleton ToolRegistry for FastAPI dependency injection."""
    return create_default_tool_registry()


__all__ = [
    "BaseTool",
    "ErrorBehavior",
    "Role",
    "ToolContext",
    "ToolDefinitionSchema",
    "ToolExecutionResult",
    "ToolRegistry",
    "create_default_tool_registry",
    "get_tool_registry",
]
