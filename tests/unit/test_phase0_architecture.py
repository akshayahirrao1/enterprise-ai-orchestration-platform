import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class TestPhase0Architecture(unittest.TestCase):
    def test_core_configuration_files_exist(self):
        """Verify that essential root configuration and documentation files exist."""
        self.assertTrue((REPO_ROOT / "README.md").is_file(), "README.md must exist in root")
        self.assertTrue((REPO_ROOT / ".gitignore").is_file(), ".gitignore must exist in root")
        self.assertTrue((REPO_ROOT / ".env.example").is_file(), ".env.example must exist in root")
        self.assertTrue(
            (REPO_ROOT / "pyproject.toml").is_file(), "pyproject.toml must exist in root"
        )

    def test_architecture_documentation_exists(self):
        """Verify that core architectural design documents exist."""
        arch_dir = REPO_ROOT / "docs" / "architecture"
        self.assertTrue(
            (arch_dir / "system-overview.md").is_file(), "system-overview.md must exist"
        )
        self.assertTrue((arch_dir / "data-flow.md").is_file(), "data-flow.md must exist")

    def test_architectural_decision_records(self):
        """Verify that all required ADRs exist and conform to the ADR specification."""
        adrs_dir = REPO_ROOT / "docs" / "decisions"
        self.assertTrue(adrs_dir.is_dir(), "docs/decisions/ directory must exist")

        expected_adrs = [
            "ADR-001-fastapi-backend-framework.md",
            "ADR-002-langgraph-stateful-orchestration.md",
            "ADR-003-postgresql-persistence-and-audit.md",
            "ADR-004-redis-caching-and-rate-limiting.md",
            "ADR-005-rabbitmq-asynchronous-worker-queues.md",
            "ADR-006-qdrant-vector-database.md",
            "ADR-007-local-first-llm-gateway-ollama.md",
        ]

        for adr_filename in expected_adrs:
            adr_path = adrs_dir / adr_filename
            self.assertTrue(adr_path.is_file(), f"Missing ADR: {adr_filename}")

            content = adr_path.read_text(encoding="utf-8")
            self.assertIn("## Status", content, f"{adr_filename} missing Status section")
            self.assertIn("## Context", content, f"{adr_filename} missing Context section")
            self.assertIn("## Decision", content, f"{adr_filename} missing Decision section")
            self.assertIn(
                "## Alternatives Considered",
                content,
                f"{adr_filename} missing Alternatives section",
            )
            self.assertIn(
                "## Consequences", content, f"{adr_filename} missing Consequences section"
            )

    def test_env_example_has_critical_keys(self):
        """Verify that .env.example contains essential configuration keys."""
        env_content = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        critical_keys = [
            "APP_NAME",
            "APP_ENV",
            "API_V1_PREFIX",
            "SERVER_PORT",
            "DEFAULT_LLM_PROVIDER",
            "OLLAMA_BASE_URL",
            "DEFAULT_MODEL",
            "DATABASE_URL",
            "REDIS_URL",
            "RABBITMQ_URL",
            "QDRANT_URL",
            "MAX_AGENT_ITERATIONS",
        ]
        for key in critical_keys:
            self.assertIn(
                f"{key}=", env_content, f"Missing critical configuration key in .env.example: {key}"
            )

    def test_pyproject_toml_is_valid(self):
        """Verify pyproject.toml parses properly and contains necessary project metadata."""
        pyproject_path = REPO_ROOT / "pyproject.toml"
        with open(pyproject_path, "rb") as f:
            data = tomllib.load(f)

        project = data.get("project", {})
        self.assertEqual(project.get("name"), "enterprise-ai-orchestration-platform")
        self.assertIn("fastapi", "".join(project.get("dependencies", [])))
        self.assertIn("pydantic", "".join(project.get("dependencies", [])))


if __name__ == "__main__":
    unittest.main()
