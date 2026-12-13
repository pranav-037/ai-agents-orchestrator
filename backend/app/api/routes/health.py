from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings, get_settings
from app.database.session import check_database_connection, engine
from app.schemas.health import DependencyStatus, HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])


def get_db_engine() -> AsyncEngine:
    """Dependency returning the active SQLAlchemy async engine."""
    return engine


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
async def health_check(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Return service liveness status."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        environment=settings.app_env,
        timestamp=datetime.now(UTC),
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness check",
    responses={
        status.HTTP_200_OK: {"description": "Service and required dependencies are ready"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Required dependency unavailable"},
    },
)
async def readiness_check(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    db_engine: Annotated[AsyncEngine, Depends(get_db_engine)],
) -> ReadinessResponse:
    """Verify database connectivity and report dependency readiness."""
    db_ok, db_detail = await check_database_connection(db_engine)

    dependencies: dict[str, DependencyStatus] = {
        "database": DependencyStatus(
            status="ok" if db_ok else "unavailable",
            detail=db_detail if db_ok else "Database connection failed",
        ),
        "redis": DependencyStatus(
            status="disabled" if not settings.redis_enabled else "ok",
            detail="Redis disabled by configuration" if not settings.redis_enabled else None,
        ),
    }

    overall_ready = db_ok
    if not overall_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if overall_ready else "degraded",
        service=settings.app_name,
        dependencies=dependencies,
        timestamp=datetime.now(UTC),
    )
