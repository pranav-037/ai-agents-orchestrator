from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness response schema."""

    status: Literal["ok"]
    service: str
    environment: str
    timestamp: datetime


class DependencyStatus(BaseModel):
    """Status of an individual infrastructure dependency."""

    status: Literal["ok", "unavailable", "disabled"]
    detail: str | None = None


class ReadinessResponse(BaseModel):
    """Readiness response schema reporting dependency health."""

    status: Literal["ready", "degraded"]
    service: str
    dependencies: dict[str, DependencyStatus]
    timestamp: datetime
