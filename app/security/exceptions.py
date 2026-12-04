"""
Security-specific domain exceptions mapped cleanly by FastAPI global exception handlers.
"""

from typing import Any

from fastapi import status

from app.exceptions.handlers import AppBaseException


class PromptInjectionError(AppBaseException):
    """Raised when input fails prompt-injection or jailbreak guardrails."""

    def __init__(
        self,
        message: str = "Request blocked due to detected prompt injection or policy violation.",
        categories: list[str] | None = None,
        risk_score: float = 1.0,
    ) -> None:
        details: dict[str, Any] = {
            "categories": categories or [],
            "risk_score": risk_score,
        }
        super().__init__(message, status_code=status.HTTP_400_BAD_REQUEST, details=details)


class GuardrailViolationError(AppBaseException):
    """Raised when input or output violates enterprise content/security policies."""

    def __init__(self, message: str, categories: list[str] | None = None) -> None:
        super().__init__(
            message,
            status_code=status.HTTP_400_BAD_REQUEST,
            details={"categories": categories or []},
        )


class AuthenticationError(AppBaseException):
    """Raised when API key authentication is missing or invalid."""

    def __init__(self, message: str = "Invalid or missing API key.") -> None:
        super().__init__(message, status_code=status.HTTP_401_UNAUTHORIZED)


class RateLimitExceededError(AppBaseException):
    """Raised when a caller exceeds configured per-minute request quotas."""

    def __init__(self, limit: int, retry_after_seconds: int = 60) -> None:
        super().__init__(
            f"Rate limit exceeded ({limit} requests/minute).",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            details={"limit": limit, "retry_after_seconds": retry_after_seconds},
        )
