"""
Enterprise AI Orchestration Platform - Main Application Entrypoint.
"""

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.config.settings import Settings, get_settings
from app.exceptions.handlers import setup_exception_handlers
from app.routers.agents import router as agents_router
from app.routers.chat import router as chat_router
from app.routers.health import router as health_router
from app.routers.rag import router as rag_router
from app.routers.tools import router as tools_router
from app.routers.workflows import router as workflows_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("enterprise-ai-orchestrator")


class RequestCorrelationMiddleware(BaseHTTPMiddleware):
    """Ensures every incoming request has a unique correlation ID."""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or f"req-{uuid.uuid4().hex[:12]}"
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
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

    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.getLogger().setLevel(log_level)
    logger.setLevel(log_level)

    app = FastAPI(
        title=settings.app_name,
        description="Enterprise AI Orchestration & Autonomous Workflow Platform API",
        version="0.1.0",
        docs_url=None if settings.app_env == "production" and not settings.debug else "/docs",
        redoc_url=None if settings.app_env == "production" and not settings.debug else "/redoc",
        lifespan=lifespan,
    )

    # Correlation ID Middleware
    app.add_middleware(RequestCorrelationMiddleware)

    # CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register Domain Exception Handlers
    setup_exception_handlers(app)

    # Mount Routers
    app.include_router(health_router)
    app.include_router(chat_router)
    app.include_router(tools_router)
    app.include_router(rag_router)
    app.include_router(workflows_router)
    app.include_router(agents_router)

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
