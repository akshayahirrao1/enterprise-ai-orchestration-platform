"""
Unit tests verifying Phase 2 containerization artifacts, Compose files,
deployment documentation, and production configuration guardrails.
"""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.config.settings import Settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_docker_files_exist():
    """Verify Dockerfile, .dockerignore, Compose files, and deployment docs exist."""
    assert (REPO_ROOT / "Dockerfile").is_file()
    assert (REPO_ROOT / ".dockerignore").is_file()
    assert (REPO_ROOT / "docker-compose.yml").is_file()
    assert (REPO_ROOT / "docker-compose.prod.yml").is_file()
    assert (REPO_ROOT / "docs" / "deployment.md").is_file()


def test_dockerfile_follows_security_and_multistage_practices():
    """Verify multi-stage build, non-root user, healthcheck, and port exposure."""
    content = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "AS builder" in content
    assert "AS runtime" in content
    assert "USER appuser" in content
    assert "HEALTHCHECK" in content
    assert "EXPOSE 8000" in content
    assert "uvicorn" in content


def test_dockerignore_excludes_secrets_and_dev_artifacts():
    """Verify .dockerignore prevents baking secrets or local caches into images."""
    content = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in [".git/", ".venv/", ".env", "__pycache__/", "tests/"]:
        assert pattern in content


def test_docker_compose_yaml_valid():
    """Verify docker-compose.yml and docker-compose.prod.yml parse cleanly."""
    dev_compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert "services" in dev_compose
    assert "api" in dev_compose["services"]
    assert "healthcheck" in dev_compose["services"]["api"]
    assert "ollama" in dev_compose["services"]
    assert "local-llm" in dev_compose["services"]["ollama"]["profiles"]

    prod_compose = yaml.safe_load(
        (REPO_ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    )
    assert "services" in prod_compose
    api_prod = prod_compose["services"]["api"]
    assert api_prod["read_only"] is True
    assert "no-new-privileges:true" in api_prod["security_opt"]
    assert api_prod["environment"]["APP_ENV"] == "production"


def test_production_settings_rejects_debug_mode():
    """Verify APP_ENV=production refuses to start if DEBUG=True."""
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            APP_ENV="production",
            DEBUG=True,
            SECRET_KEY="a-very-strong-production-secret-key-over-32-chars",
        )
    assert "DEBUG must be False" in str(exc_info.value)


def test_production_settings_rejects_default_secret_key():
    """Verify APP_ENV=production refuses to start with insecure placeholder SECRET_KEY."""
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            APP_ENV="production",
            DEBUG=False,
        )
    assert "SECRET_KEY" in str(exc_info.value)


def test_production_settings_rejects_short_secret_key():
    """Verify APP_ENV=production enforces minimum 32-char SECRET_KEY."""
    with pytest.raises(ValidationError):
        Settings(
            APP_ENV="production",
            DEBUG=False,
            SECRET_KEY="too-short",
        )


def test_production_app_disables_swagger_docs():
    """Verify production FastAPI app disables /docs and /redoc when debug is False."""
    prod_settings = Settings(
        APP_ENV="production",
        DEBUG=False,
        SECRET_KEY="super-secure-random-enterprise-secret-key-32-plus",
        DEFAULT_LLM_PROVIDER="mock",
    )
    prod_app = create_app(settings=prod_settings)
    assert prod_app.docs_url is None
    assert prod_app.redoc_url is None
