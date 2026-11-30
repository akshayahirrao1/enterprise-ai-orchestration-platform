"""
Unit tests for application configuration and settings.
"""

from app.config.settings import Settings, get_settings


def test_default_settings():
    """Verify default settings values when initialized."""
    settings = Settings()
    assert settings.app_name == "Enterprise-AI-Orchestrator"
    assert settings.server_port == 8000
    assert settings.default_llm_provider in ["mock", "ollama"]
    assert settings.default_model == "llama3.2:3b"
    assert settings.llm_timeout_seconds == 60.0


def test_settings_custom_overrides():
    """Verify settings can be overridden explicitly."""
    settings = Settings(
        APP_NAME="Custom-Orchestrator",
        APP_ENV="staging",
        DEFAULT_MODEL="mistral:latest",
        LLM_TIMEOUT_SECONDS=30.0,
    )
    assert settings.app_name == "Custom-Orchestrator"
    assert settings.app_env == "staging"
    assert settings.default_model == "mistral:latest"
    assert settings.llm_timeout_seconds == 30.0


def test_get_settings_caching():
    """Verify get_settings returns a cached singleton instance."""
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
