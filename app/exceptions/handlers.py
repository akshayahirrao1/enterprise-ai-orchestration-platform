"""
Standard domain exceptions and global FastAPI error handlers.
"""

from typing import Any, Dict
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class AppBaseException(Exception):
    """Base exception for all application domain errors."""

    def __init__(self, message: str, status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class LLMProviderError(AppBaseException):
    """Raised when an external or local LLM provider fails."""

    def __init__(self, message: str, status_code: int = status.HTTP_502_BAD_GATEWAY):
        super().__init__(message, status_code=status_code)


class LLMTimeoutError(LLMProviderError):
    """Raised when an LLM inference call exceeds configured timeout."""

    def __init__(self, message: str = "LLM inference request timed out"):
        super().__init__(message, status_code=status.HTTP_504_GATEWAY_TIMEOUT)


class InvalidModelError(AppBaseException):
    """Raised when an unrecognized model is requested."""

    def __init__(self, message: str):
        super().__init__(message, status_code=status.HTTP_400_BAD_REQUEST)


def setup_exception_handlers(app: FastAPI) -> None:
    """Register custom exception handlers with the FastAPI application."""

    @app.exception_handler(AppBaseException)
    async def app_base_exception_handler(request: Request, exc: AppBaseException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        payload: Dict[str, Any] = {
            "error": exc.__class__.__name__,
            "detail": exc.message,
            "status_code": exc.status_code,
            "request_id": request_id,
        }
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(Exception)
    async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        payload: Dict[str, Any] = {
            "error": "InternalServerError",
            "detail": "An unexpected server error occurred.",
            "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
            "request_id": request_id,
        }
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=payload
        )
