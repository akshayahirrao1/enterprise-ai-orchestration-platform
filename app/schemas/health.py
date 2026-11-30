"""
Health check and system status response schemas.
"""

from datetime import datetime, timezone
from typing import Dict
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = Field(default="healthy", description="Application health status")
    app_name: str = Field(..., description="Name of the application")
    version: str = Field(..., description="Current application semantic version")
    environment: str = Field(..., description="Running environment (development, staging, production)")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp of the health check",
    )


class ReadinessResponse(BaseModel):
    status: str = Field(default="ready", description="Overall readiness status")
    components: Dict[str, str] = Field(
        default_factory=dict, description="Health status of downstream dependencies"
    )
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp of readiness probe",
    )
