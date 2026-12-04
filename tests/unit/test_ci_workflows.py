"""
Unit tests verifying GitHub Actions CI and security workflow definitions.
"""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_ci_workflow_exists_and_has_required_jobs():
    """Verify .github/workflows/ci.yml parses cleanly and covers all mandatory CI stages."""
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert ci_path.is_file(), "ci.yml must exist"

    data = yaml.safe_load(ci_path.read_text(encoding="utf-8"))
    assert "jobs" in data
    jobs = data["jobs"]
    assert "lint-and-typecheck" in jobs
    assert "unit-tests" in jobs
    assert "docker-build-and-smoke" in jobs

    raw_text = ci_path.read_text(encoding="utf-8")
    for expected_cmd in [
        "ruff format --check",
        "ruff check",
        "mypy app",
        "pytest tests/unit",
        "docker build",
    ]:
        assert expected_cmd in raw_text, f"ci.yml missing '{expected_cmd}'"


def test_security_workflow_exists_and_has_scanners():
    """Verify .github/workflows/security.yml parses cleanly and runs CVE/SAST scanners."""
    sec_path = REPO_ROOT / ".github" / "workflows" / "security.yml"
    assert sec_path.is_file(), "security.yml must exist"

    data = yaml.safe_load(sec_path.read_text(encoding="utf-8"))
    assert "jobs" in data
    assert "dependency-and-code-security" in data["jobs"]

    raw_text = sec_path.read_text(encoding="utf-8")
    assert "pip-audit" in raw_text
    assert "bandit" in raw_text
