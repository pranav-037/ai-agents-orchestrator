from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.database.models import AuditLog
from app.database.seed import DEFAULT_DEMO_PASSWORD, seed_database
from app.security.jwt import create_access_token


async def test_bootstrap_admin_and_login_flow(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Initial bootstrap creates Admin, then login issues a valid JWT."""
    # Non-admin bootstrap must fail
    bad_bootstrap = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "first@nexus.example",
            "full_name": "First User",
            "password": "StrongPassword!123",
            "role": "Viewer",
        },
    )
    assert bad_bootstrap.status_code == 400

    # Admin bootstrap succeeds
    res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin@nexus.example",
            "full_name": "Root Admin",
            "password": "StrongPassword!123",
            "role": "Admin",
        },
    )
    assert res.status_code == 201
    user_data = res.json()
    assert user_data["email"] == "admin@nexus.example"
    assert user_data["role"] == "Admin"
    assert "hashed_password" not in user_data

    # Login succeeds
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin@nexus.example", "password": "StrongPassword!123"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    # /auth/me returns authenticated user
    me_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "admin@nexus.example"

    # Audit log recorded login_succeeded
    logs = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.event_type == "login_succeeded")
        )
    ).scalars().all()
    assert len(logs) == 1


async def test_login_invalid_password_rejected_and_logged(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Wrong password returns 401 and logs login_failed without leaking secrets."""
    await seed_database(db_session)

    res = await client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@nexus-demo.example", "password": "WrongPassword!"},
    )
    assert res.status_code == 401

    logs = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.event_type == "login_failed")
        )
    ).scalars().all()
    assert len(logs) == 1


async def test_unauthenticated_and_expired_token_rejected(
    client: AsyncClient, db_session: AsyncSession, test_settings: Settings
) -> None:
    """Missing, malformed, and expired tokens return 401."""
    await seed_database(db_session)

    no_auth = await client.get("/api/v1/auth/me")
    assert no_auth.status_code == 401

    bad_auth = await client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert bad_auth.status_code == 401

    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin@nexus-demo.example", "password": DEFAULT_DEMO_PASSWORD},
    )
    user_id = login_res.json()["user"]["id"]

    import uuid

    expired_token = create_access_token(
        uuid.UUID(user_id),
        "Admin",
        test_settings,
        expires_delta=timedelta(minutes=-5),
    )
    exp_res = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"}
    )
    assert exp_res.status_code == 401
