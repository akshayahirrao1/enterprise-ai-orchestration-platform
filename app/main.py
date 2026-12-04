"""
Enterprise AI Orchestration Platform - Main Application Entrypoint.
"""

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.config.settings import Settings, get_settings
from app.exceptions.handlers import setup_exception_handlers
from app.observability.context import (
    bind_context,
    get_context,
    new_trace_id,
    parse_traceparent,
    reset_context,
)
from app.observability.logging import configure_logging
from app.observability.metrics import get_metrics_registry
from app.observability.tracing import get_tracer
from app.routers.agents import router as agents_router
from app.routers.chat import router as chat_router
from app.routers.health import router as health_router
from app.routers.observability import prometheus_router
from app.routers.observability import router as observability_router
from app.routers.rag import router as rag_router
from app.routers.security import router as security_router
from app.routers.tools import router as tools_router
from app.routers.workflows import router as workflows_router
from app.security.auth import SlidingWindowRateLimiter, verify_api_key
from app.security.exceptions import AuthenticationError, RateLimitExceededError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("enterprise-ai-orchestrator")


class RequestCorrelationMiddleware(BaseHTTPMiddleware):
    """Binds request/trace correlation IDs, opens root HTTP span, and records HTTP metrics."""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or f"req-{uuid.uuid4().hex[:12]}"
        tp_trace, tp_parent = parse_traceparent(request.headers.get("traceparent"))
        trace_id = tp_trace or request.headers.get("X-Trace-ID") or new_trace_id()
        user_id = request.headers.get("X-User-ID") or "anonymous"
        role = request.headers.get("X-User-Role") or "USER"

        request.state.request_id = request_id
        request.state.trace_id = trace_id

        tokens = bind_context(
            request_id=request_id,
            trace_id=trace_id,
            user_id=user_id,
            role=role,
        )
        t0 = time.perf_counter()
        status_code = 500
        root_span_id = ""
        try:
            with get_tracer().start_span(
                f"HTTP {request.method} {request.url.path}",
                kind="server",
                trace_id=trace_id,
                parent_span_id=tp_parent,
                attributes={"method": request.method, "path": request.url.path},
            ) as span:
                root_span_id = get_context().get("span_id", "")
                response = await call_next(request)
                status_code = response.status_code
                span.set_attribute("status_code", status_code)
                response.headers["X-Request-ID"] = request_id
                response.headers["X-Trace-ID"] = trace_id
                if len(trace_id) == 32 and len(root_span_id) == 16:
                    response.headers["traceparent"] = f"00-{trace_id}-{root_span_id}-01"
                return response
        finally:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            metrics = get_metrics_registry()
            lbls = {
                "method": request.method,
                "path": request.url.path,
                "status_code": str(status_code),
            }
            metrics.inc("http_requests_total", labels=lbls)
            metrics.observe("http_request_duration_ms", value=elapsed_ms, labels=lbls)
            reset_context(tokens)


class SecurityEnforcementMiddleware(BaseHTTPMiddleware):
    """Optional API-key enforcement and sliding-window rate limiting for API routes."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings
        self.rate_limiter = SlidingWindowRateLimiter(
            requests_per_minute=settings.rate_limit_requests_per_minute
        )

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith(self.settings.api_v1_prefix):
            return await call_next(request)

        request_id = getattr(request.state, "request_id", "unknown")
        api_key = request.headers.get(self.settings.api_key_header_name)
        client_key = (
            api_key
            or request.headers.get("X-User-ID")
            or (request.client.host if request.client else "anonymous")
        )

        try:
            if self.settings.enable_api_key_auth:
                verify_api_key(
                    api_key,
                    self.settings.default_api_key,
                    request_id=request_id,
                )
            remaining = self.rate_limiter.check(
                client_key,
                limit_override=self.settings.rate_limit_requests_per_minute,
                request_id=request_id,
            )
        except (AuthenticationError, RateLimitExceededError) as exc:
            headers = {"X-Request-ID": request_id}
            if isinstance(exc, RateLimitExceededError):
                headers["Retry-After"] = str(exc.details.get("retry_after_seconds", 60))
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "error": exc.__class__.__name__,
                    "detail": exc.message,
                    "status_code": exc.status_code,
                    "request_id": request_id,
                    "metadata": exc.details,
                },
                headers=headers,
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager for startup and graceful shutdown."""
    settings = get_settings()
    logger.info(
        f"Starting {settings.app_name} [env={settings.app_env}, provider={settings.default_llm_provider}]"
    )
    yield
    logger.info(f"Shutting down {settings.app_name}")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Application factory for the Enterprise AI Orchestration Platform."""
    if settings is None:
        settings = get_settings()

    configure_logging(
        level=settings.log_level,
        json_format=settings.enable_json_logging,
    )
    logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))

    app = FastAPI(
        title=settings.app_name,
        description="Enterprise AI Orchestration & Autonomous Workflow Platform API",
        version="0.1.0",
        docs_url=None if settings.app_env == "production" and not settings.debug else "/docs",
        redoc_url=None if settings.app_env == "production" and not settings.debug else "/redoc",
        lifespan=lifespan,
    )

    # Security Enforcement Middleware (runs inside CORS + Correlation)
    app.add_middleware(SecurityEnforcementMiddleware, settings=settings)

    # CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Correlation ID Middleware (outermost: sets request_id before other middlewares)
    app.add_middleware(RequestCorrelationMiddleware)

    # Register Domain Exception Handlers
    setup_exception_handlers(app)

    # Mount Routers
    app.include_router(health_router)
    app.include_router(prometheus_router)
    app.include_router(chat_router)
    app.include_router(tools_router)
    app.include_router(rag_router)
    app.include_router(workflows_router)
    app.include_router(agents_router)
    app.include_router(security_router)
    app.include_router(observability_router)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    config = get_settings()
    uvicorn.run(
        "app.main:app",
        host=config.server_host,
        port=config.server_port,
        reload=config.debug,
    )
