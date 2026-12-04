"""
Health and readiness probe router.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.config.settings import Settings, get_settings
from app.llm import get_llm_gateway
from app.llm.gateway import LLMGateway
from app.schemas.health import HealthResponse, ReadinessResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Liveness Probe")
async def get_health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Liveness probe verifying that the application process is running."""
    return HealthResponse(
        status="healthy",
        app_name=settings.app_name,
        version="0.1.0",
        environment=settings.app_env,
    )


@router.get("/health/ready", response_model=ReadinessResponse, summary="Readiness Probe")
async def get_readiness(
    llm_gateway: Annotated[LLMGateway, Depends(get_llm_gateway)],
) -> ReadinessResponse:
    """Readiness probe verifying that dependencies (e.g. LLM Gateway) are accessible."""
    llm_healthy = await llm_gateway.health_check()
    provider_statuses = await llm_gateway.health_check_all()

    components: dict[str, str] = {
        "llm_gateway": "ready" if llm_healthy else "unavailable",
    }
    for provider_name, is_up in provider_statuses.items():
        components[f"provider:{provider_name}"] = "ready" if is_up else "unavailable"

    overall_status = "ready" if llm_healthy else "degraded"
    return ReadinessResponse(status=overall_status, components=components)
