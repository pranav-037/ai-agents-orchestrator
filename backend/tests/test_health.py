from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine

from app.api.routes.health import get_db_engine
from app.core.config import Settings
from app.main import create_app


async def test_health_endpoint(client: AsyncClient) -> None:
    """GET /health returns 200 OK with service metadata and correlation header."""
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "Nexus Agents"
    assert body["environment"] == "test"
    assert "X-Correlation-ID" in response.headers


async def test_readiness_endpoint_healthy(client: AsyncClient) -> None:
    """GET /ready returns 200 when database connectivity check succeeds."""
    response = await client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["dependencies"]["database"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "disabled"


async def test_readiness_endpoint_unavailable_db(test_settings: Settings) -> None:
    """GET /ready returns 503 when database is unreachable."""
    broken_engine = create_async_engine("postgresql+asyncpg://invalid:invalid@127.0.0.1:1/none")
    app = create_app(settings_override=test_settings)
    app.dependency_overrides[get_db_engine] = lambda: broken_engine

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        response = await ac.get("/ready")

    await broken_engine.dispose()
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["database"]["status"] == "unavailable"


async def test_swagger_openapi_available(client: AsyncClient) -> None:
    """Swagger UI (/docs) and OpenAPI schema (/openapi.json) are exposed."""
    docs_res = await client.get("/docs")
    openapi_res = await client.get("/openapi.json")
    assert docs_res.status_code == 200
    assert openapi_res.status_code == 200
    assert openapi_res.json()["info"]["title"] == "Nexus Agents"
