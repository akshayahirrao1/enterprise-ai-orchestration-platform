"""
Application Configuration and Settings Management using Pydantic Settings.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_SECRET_PREFIXES = (
    "dev-insecure-",
    "change-this-in-production",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application Core ---
    app_name: str = Field(default="Enterprise-AI-Orchestrator", alias="APP_NAME")
    app_env: Literal["development", "staging", "production", "test"] = Field(
        default="development", alias="APP_ENV"
    )
    debug: bool = Field(default=True, alias="DEBUG")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    api_v1_prefix: str = Field(default="/api/v1", alias="API_V1_PREFIX")
    secret_key: str = Field(
        default="dev-insecure-secret-key-change-in-production-min-32-chars",
        alias="SECRET_KEY",
    )

    # --- Server Configuration ---
    server_host: str = Field(default="0.0.0.0", alias="SERVER_HOST")
    server_port: int = Field(default=8000, alias="SERVER_PORT")
    server_workers: int = Field(default=1, alias="SERVER_WORKERS")

    # --- Security & Authentication ---
    api_key_header_name: str = Field(default="X-API-Key", alias="API_KEY_HEADER_NAME")
    default_api_key: str = Field(default="dev-enterprise-api-key-12345", alias="DEFAULT_API_KEY")
    enable_api_key_auth: bool = Field(default=False, alias="ENABLE_API_KEY_AUTH")
    enable_guardrails: bool = Field(default=True, alias="ENABLE_GUARDRAILS")
    redact_pii_in_responses: bool = Field(default=True, alias="REDACT_PII_IN_RESPONSES")
    rate_limit_requests_per_minute: int = Field(default=120, alias="RATE_LIMIT_REQUESTS_PER_MINUTE")
    allowed_origins: list[str] = Field(
        default=["http://localhost:3000", "http://localhost:8000"],
        alias="ALLOWED_ORIGINS",
    )

    # --- Observability & Telemetry ---
    enable_json_logging: bool = Field(default=False, alias="ENABLE_JSON_LOGGING")
    enable_metrics: bool = Field(default=True, alias="ENABLE_METRICS")

    # --- LLM Gateway & Providers ---
    default_llm_provider: Literal["ollama", "openai", "mock"] = Field(
        default="mock", alias="DEFAULT_LLM_PROVIDER"
    )
    fallback_provider: Literal["ollama", "openai", "mock"] | None = Field(
        default=None, alias="FALLBACK_PROVIDER"
    )
    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    default_model: str = Field(default="llama3.2:3b", alias="DEFAULT_MODEL")
    fast_model: str = Field(default="llama3.2:1b", alias="FAST_MODEL")
    strong_model: str = Field(default="llama3.2:3b", alias="STRONG_MODEL")
    fallback_model: str = Field(default="llama3.2:1b", alias="FALLBACK_MODEL")
    llm_timeout_seconds: float = Field(default=60.0, alias="LLM_TIMEOUT_SECONDS")
    llm_max_retries: int = Field(default=2, alias="LLM_MAX_RETRIES")
    llm_retry_backoff_factor: float = Field(default=1.5, alias="LLM_RETRY_BACKOFF_FACTOR")
    llm_retry_base_wait_seconds: float = Field(default=0.5, alias="LLM_RETRY_BASE_WAIT_SECONDS")

    # --- Vector Database & RAG ---
    vector_db_type: Literal["inmemory", "qdrant"] = Field(
        default="inmemory", alias="VECTOR_DB_TYPE"
    )
    qdrant_url: str = Field(default="http://localhost:6333", alias="QDRANT_URL")
    qdrant_collection: str = Field(default="enterprise_knowledge", alias="QDRANT_COLLECTION")
    embedder_type: Literal["hash", "ollama"] = Field(default="hash", alias="EMBEDDER_TYPE")
    embedding_model: str = Field(default="all-MiniLM-L6-v2", alias="EMBEDDING_MODEL")
    embedding_dimension: int = Field(default=384, alias="EMBEDDING_DIMENSION")
    rag_chunk_size: int = Field(default=500, alias="RAG_CHUNK_SIZE")
    rag_chunk_overlap: int = Field(default=80, alias="RAG_CHUNK_OVERLAP")

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        """Enforce secure defaults when running in production."""
        if self.app_env == "production":
            if self.debug:
                raise ValueError("DEBUG must be False when APP_ENV is 'production'.")
            if len(self.secret_key) < 32 or any(
                self.secret_key.startswith(prefix) for prefix in _INSECURE_SECRET_PREFIXES
            ):
                raise ValueError(
                    "SECRET_KEY must be a strong, non-default secret (>=32 chars) in production."
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton instance of application settings."""
    return Settings()
