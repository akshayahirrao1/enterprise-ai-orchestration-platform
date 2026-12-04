"""
Standard domain exceptions and global FastAPI error handlers.
"""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class AppBaseException(Exception):
    """Base exception for all application domain errors."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class LLMProviderError(AppBaseException):
    """Raised when an external or local LLM provider fails."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_502_BAD_GATEWAY,
        provider: str | None = None,
        model: str | None = None,
        retryable: bool = True,
    ):
        details: dict[str, Any] = {"retryable": retryable}
        if provider:
            details["provider"] = provider
        if model:
            details["model"] = model
        super().__init__(message, status_code=status_code, details=details)
        self.provider = provider
        self.model = model
        self.retryable = retryable


class LLMTimeoutError(LLMProviderError):
    """Raised when an LLM inference call exceeds configured timeout."""

    def __init__(
        self,
        message: str = "LLM inference request timed out",
        provider: str | None = None,
        model: str | None = None,
    ):
        super().__init__(
            message,
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            provider=provider,
            model=model,
            retryable=True,
        )


class AllProvidersFailedError(AppBaseException):
    """Raised when both primary and fallback LLM providers fail."""

    def __init__(self, message: str, attempts: list[dict[str, Any]] | None = None):
        super().__init__(
            message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            details={"attempts": attempts or []},
        )


class InvalidModelError(AppBaseException):
    """Raised when an unrecognized model or provider is requested."""

    def __init__(self, message: str):
        super().__init__(message, status_code=status.HTTP_400_BAD_REQUEST)


class ToolNotFoundError(AppBaseException):
    """Raised when a requested tool does not exist in the ToolRegistry."""

    def __init__(self, tool_name: str):
        super().__init__(
            f"Tool '{tool_name}' is not registered.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"tool_name": tool_name},
        )


class ToolPermissionError(AppBaseException):
    """Raised when a caller lacks RBAC permission to execute a tool."""

    def __init__(self, tool_name: str, role: str):
        super().__init__(
            f"Role '{role}' is not authorized to execute tool '{tool_name}'.",
            status_code=status.HTTP_403_FORBIDDEN,
            details={"tool_name": tool_name, "role": role},
        )


class ToolValidationError(AppBaseException):
    """Raised when tool input arguments or outputs fail schema validation."""

    def __init__(self, tool_name: str, detail: str):
        super().__init__(
            f"Validation error for tool '{tool_name}': {detail}",
            status_code=status.HTTP_400_BAD_REQUEST,
            details={"tool_name": tool_name},
        )


class ToolTimeoutError(AppBaseException):
    """Raised when a tool execution exceeds its configured timeout."""

    def __init__(self, tool_name: str, timeout_seconds: float):
        super().__init__(
            f"Tool '{tool_name}' timed out after {timeout_seconds}s.",
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            details={"tool_name": tool_name, "timeout_seconds": timeout_seconds},
        )


class ToolExecutionError(AppBaseException):
    """Raised when a tool fails during execution."""

    def __init__(self, tool_name: str, detail: str):
        super().__init__(
            f"Tool '{tool_name}' failed: {detail}",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            details={"tool_name": tool_name},
        )


def setup_exception_handlers(app: FastAPI) -> None:
    """Register custom exception handlers with the FastAPI application."""

    @app.exception_handler(AppBaseException)
    async def app_base_exception_handler(request: Request, exc: AppBaseException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        payload: dict[str, Any] = {
            "error": exc.__class__.__name__,
            "detail": exc.message,
            "status_code": exc.status_code,
            "request_id": request_id,
        }
        if exc.details:
            payload["metadata"] = exc.details
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(Exception)
    async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        payload: dict[str, Any] = {
            "error": "InternalServerError",
            "detail": "An unexpected server error occurred.",
            "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
            "request_id": request_id,
        }
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=payload)
