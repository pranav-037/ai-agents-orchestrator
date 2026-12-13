from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.api.routes.health import get_db_engine
from app.core.config import Settings, get_settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated settings for automated tests."""
    return Settings(
        app_env="test",
        database_url="sqlite+aiosqlite:///:memory:",
        log_level="WARNING",
        redis_enabled=False,
    )


@pytest.fixture
async def test_engine(test_settings: Settings) -> AsyncGenerator[AsyncEngine, None]:
    """Create an in-memory async SQLite engine for tests."""
    engine = create_async_engine(test_settings.database_url)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def client(
    test_settings: Settings, test_engine: AsyncEngine
) -> AsyncGenerator[AsyncClient, None]:
    """Return an AsyncClient bound to the FastAPI app with test DB engine."""
    app = create_app(settings_override=test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db_engine] = lambda: test_engine
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client
