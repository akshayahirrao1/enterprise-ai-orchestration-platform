"""
Sandboxed File Search Tool with strict path traversal protection.
"""

from pathlib import Path

from pydantic import BaseModel, Field

from app.tools.base import BaseTool, ErrorBehavior, Role, ToolContext


class FileSearchInput(BaseModel):
    query: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Filename substring or text keyword to search for",
    )
    subdirectory: str = Field(
        default=".",
        max_length=128,
        description="Optional relative subdirectory inside the allowed root directory",
    )
    max_results: int = Field(default=10, ge=1, le=50)


class FileMatch(BaseModel):
    path: str
    matched_in: str
    preview: str | None = None


class FileSearchOutput(BaseModel):
    query: str
    matches: list[FileMatch]
    total_matches: int


class FileSearchTool(BaseTool):
    """Searches filenames and text contents strictly within a configured sandbox directory."""

    name = "file_search"
    description = "Search filenames and text inside approved workspace documentation directories."
    input_schema = FileSearchInput
    output_schema = FileSearchOutput
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER"}
    timeout_seconds = 5.0
    error_behavior: ErrorBehavior = "return_error"

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()

    def _resolve_safe_dir(self, subdirectory: str) -> Path:
        candidate = (self.root_dir / subdirectory).resolve()
        if not candidate.is_relative_to(self.root_dir):
            raise ValueError("Access denied: path traversal outside allowed root is forbidden.")
        if not candidate.exists() or not candidate.is_dir():
            raise ValueError(f"Directory '{subdirectory}' does not exist inside allowed root.")
        return candidate

    async def run(self, validated_input: BaseModel, context: ToolContext) -> FileSearchOutput:
        assert isinstance(validated_input, FileSearchInput)
        search_root = self._resolve_safe_dir(validated_input.subdirectory)
        needle = validated_input.query.lower()
        matches: list[FileMatch] = []

        for file_path in sorted(search_root.rglob("*")):
            if not file_path.is_file():
                continue
            rel_path = file_path.relative_to(self.root_dir).as_posix()

            if needle in file_path.name.lower():
                matches.append(FileMatch(path=rel_path, matched_in="filename", preview=None))
            elif file_path.suffix.lower() in {
                ".md",
                ".txt",
                ".py",
                ".toml",
                ".yml",
                ".yaml",
                ".json",
            }:
                try:
                    text = file_path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for line in text.splitlines():
                    if needle in line.lower():
                        matches.append(
                            FileMatch(
                                path=rel_path,
                                matched_in="content",
                                preview=line.strip()[:160],
                            )
                        )
                        break

            if len(matches) >= validated_input.max_results:
                break

        return FileSearchOutput(
            query=validated_input.query,
            matches=matches,
            total_matches=len(matches),
        )
