from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AuditLog
from app.database.seed import DEFAULT_DEMO_PASSWORD, seed_database


async def _login_as(client: AsyncClient, email: str) -> str:
    res = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": DEFAULT_DEMO_PASSWORD},
    )
    assert res.status_code == 200
    return str(res.json()["access_token"])


async def test_rbac_viewer_restrictions_and_denied_audit_log(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Viewer can read customers/invoices but is denied audit-logs and user management."""
    await seed_database(db_session)
    token = await _login_as(client, "viewer@nexus-demo.example")
    headers = {"Authorization": f"Bearer {token}"}

    assert (await client.get("/api/v1/customers", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/invoices", headers=headers)).status_code == 200

    denied_audit = await client.get("/api/v1/audit-logs", headers=headers)
    assert denied_audit.status_code == 403
    assert denied_audit.json()["error"]["code"] == "PERMISSION_DENIED"

    denied_users = await client.get("/api/v1/users", headers=headers)
    assert denied_users.status_code == 403

    denied_logs = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.event_type == "access_denied")
        )
    ).scalars().all()
    assert len(denied_logs) == 2


async def test_rbac_manager_and_admin_boundaries(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Manager can read audit logs but cannot manage users; Admin can manage users."""
    await seed_database(db_session)

    manager_token = await _login_as(client, "manager@nexus-demo.example")
    manager_headers = {"Authorization": f"Bearer {manager_token}"}
    assert (await client.get("/api/v1/audit-logs", headers=manager_headers)).status_code == 200
    assert (await client.get("/api/v1/users", headers=manager_headers)).status_code == 403

    admin_token = await _login_as(client, "admin@nexus-demo.example")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    users_res = await client.get("/api/v1/users", headers=admin_headers)
    assert users_res.status_code == 200
    assert len(users_res.json()) == 4

    create_res = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "new.employee@nexus-demo.example",
            "full_name": "New Employee",
            "password": "EmployeePassword!123",
            "role": "Employee",
        },
    )
    assert create_res.status_code == 201
    assert create_res.json()["role"] == "Employee"
