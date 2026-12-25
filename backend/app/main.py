import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.approvals import router as approvals_router
from app.api.routes.auth import router as auth_router
from app.api.routes.health import router as health_router
from app.api.routes.records import router as records_router
from app.api.routes.users import router as users_router
from app.api.routes.workflows import router as workflows_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.database.session import engine
from app.observability.logging import configure_logging, get_logger, set_correlation_id


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage application startup and shutdown lifecycle."""
    settings = get_settings()
    logger = get_logger(__name__)
    logger.info("application_starting", app_name=settings.app_name, environment=settings.app_env)
    yield
    await engine.dispose()
    logger.info("application_stopped")


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = settings_override or get_settings()
    configure_logging(log_level=settings.log_level, log_format=settings.log_format)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Enterprise AI Agent Orchestration Platform",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def correlation_id_middleware(request: Request, call_next) -> Response:
        correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        set_correlation_id(correlation_id)
        try:
            response = await call_next(request)
            response.headers["X-Correlation-ID"] = correlation_id
            return response
        finally:
            set_correlation_id(None)

    register_exception_handlers(app)
    app.include_router(health_router)

    api_v1 = APIRouter(prefix=settings.api_v1_prefix)
    api_v1.include_router(auth_router)
    api_v1.include_router(users_router)
    api_v1.include_router(records_router)
    api_v1.include_router(workflows_router)
    api_v1.include_router(approvals_router)
    app.include_router(api_v1)

    return app


app = create_app()
