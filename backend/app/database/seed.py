import asyncio
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Customer, Invoice, Payment, Role, Task, User
from app.database.session import async_session_factory
from app.observability.logging import get_logger
from app.security.passwords import hash_password
from app.security.rbac import ROLE_PERMISSIONS, RoleName

logger = get_logger(__name__)

DEFAULT_DEMO_PASSWORD = os.environ.get("SEED_DEMO_PASSWORD", "NexusDemo!2026")


async def seed_roles(session: AsyncSession) -> dict[str, Role]:
    """Ensure all canonical RBAC roles exist."""
    role_map: dict[str, Role] = {}
    for role_name in RoleName:
        existing = await session.scalar(select(Role).where(Role.name == role_name.value))
        perms = [p.value for p in ROLE_PERMISSIONS[role_name]]
        if existing is None:
            role = Role(
                name=role_name.value,
                description=f"Enterprise {role_name.value} role",
                permissions=perms,
            )
            session.add(role)
            await session.flush()
            role_map[role_name.value] = role
        else:
            existing.permissions = perms
            role_map[role_name.value] = existing
    return role_map


async def seed_users(session: AsyncSession, role_map: dict[str, Role]) -> dict[str, User]:
    """Seed synthetic enterprise employee accounts across all roles."""
    demo_users = [
        ("admin@nexus-demo.example", "Elena Vance", RoleName.ADMIN.value),
        ("manager@nexus-demo.example", "Marcus Chen", RoleName.MANAGER.value),
        ("employee@nexus-demo.example", "Priya Patel", RoleName.EMPLOYEE.value),
        ("viewer@nexus-demo.example", "Liam O'Connor", RoleName.VIEWER.value),
    ]
    user_map: dict[str, User] = {}
    for email, full_name, role_name in demo_users:
        existing = await session.scalar(select(User).where(User.email == email))
        if existing is None:
            user = User(
                email=email,
                full_name=full_name,
                hashed_password=hash_password(DEFAULT_DEMO_PASSWORD),
                role_id=role_map[role_name].id,
                is_active=True,
            )
            session.add(user)
            await session.flush()
            user_map[email] = user
        else:
            user_map[email] = existing
    return user_map


async def seed_business_data(session: AsyncSession, user_map: dict[str, User]) -> None:
    """Seed synthetic customers, invoices, payments, and tasks idempotently."""
    today = date.today()
    customers_spec = [
        (
            "CUST-1001",
            "Acme Global Logistics",
            "ap@acme-logistics.example",
            "strategic",
            "active",
        ),
        (
            "CUST-1002",
            "Northwind BioSystems",
            "finance@northwind-bio.example",
            "enterprise",
            "active",
        ),
        (
            "CUST-1003",
            "Helios Energy Corp",
            "billing@helios-energy.example",
            "enterprise",
            "active",
        ),
        (
            "CUST-1004",
            "Vanguard Retail Group",
            "accounts@vanguard-retail.example",
            "standard",
            "active",
        ),
    ]
    cust_map: dict[str, Customer] = {}
    for code, name, email, tier, status in customers_spec:
        existing = await session.scalar(select(Customer).where(Customer.customer_code == code))
        if existing is None:
            customer = Customer(
                customer_code=code,
                name=name,
                contact_email=email,
                tier=tier,
                status=status,
            )
            session.add(customer)
            await session.flush()
            cust_map[code] = customer
        else:
            cust_map[code] = existing

    invoices_spec = [
        (
            "INV-2026-001",
            "CUST-1001",
            Decimal("18500.00"),
            "overdue",
            today - timedelta(days=45),
            today - timedelta(days=15),
        ),
        (
            "INV-2026-002",
            "CUST-1001",
            Decimal("9200.00"),
            "open",
            today - timedelta(days=10),
            today + timedelta(days=20),
        ),
        (
            "INV-2026-003",
            "CUST-1002",
            Decimal("24000.00"),
            "paid",
            today - timedelta(days=60),
            today - timedelta(days=30),
        ),
        (
            "INV-2026-004",
            "CUST-1003",
            Decimal("14750.50"),
            "overdue",
            today - timedelta(days=52),
            today - timedelta(days=22),
        ),
        (
            "INV-2026-005",
            "CUST-1004",
            Decimal("4100.00"),
            "paid",
            today - timedelta(days=25),
            today - timedelta(days=5),
        ),
    ]
    inv_map: dict[str, Invoice] = {}
    for inv_num, cust_code, amount, status, issued, due in invoices_spec:
        existing = await session.scalar(select(Invoice).where(Invoice.invoice_number == inv_num))
        if existing is None:
            invoice = Invoice(
                customer_id=cust_map[cust_code].id,
                invoice_number=inv_num,
                amount=amount,
                currency="USD",
                status=status,
                issued_date=issued,
                due_date=due,
            )
            session.add(invoice)
            await session.flush()
            inv_map[inv_num] = invoice
        else:
            inv_map[inv_num] = existing

    payments_spec = [
        ("PAY-2026-9001", "CUST-1002", "INV-2026-003", Decimal("24000.00"), "wire", "settled", 31),
        ("PAY-2026-9002", "CUST-1004", "INV-2026-005", Decimal("4100.00"), "ach", "settled", 6),
        ("PAY-2026-9003", "CUST-1001", "INV-2026-001", Decimal("5000.00"), "ach", "settled", 10),
    ]
    for ref, cust_code, inv_num, amount, method, status, days_ago in payments_spec:
        existing = await session.scalar(select(Payment).where(Payment.payment_reference == ref))
        if existing is None:
            session.add(
                Payment(
                    customer_id=cust_map[cust_code].id,
                    invoice_id=inv_map[inv_num].id,
                    payment_reference=ref,
                    amount=amount,
                    currency="USD",
                    payment_method=method,
                    status=status,
                    paid_at=datetime.now(UTC) - timedelta(days=days_ago),
                )
            )

    existing_task = await session.scalar(
        select(Task).where(Task.title == "Review overdue Acme Global Logistics balance")
    )
    if existing_task is None:
        session.add(
            Task(
                customer_id=cust_map["CUST-1001"].id,
                invoice_id=inv_map["INV-2026-001"].id,
                assigned_to_user_id=user_map["employee@nexus-demo.example"].id,
                title="Review overdue Acme Global Logistics balance",
                description="Verify partial payment PAY-2026-9003 and prepare collection reminder.",
                status="open",
                due_date=today + timedelta(days=3),
            )
        )


async def seed_database(session: AsyncSession) -> None:
    """Run all idempotent database seeders."""
    role_map = await seed_roles(session)
    user_map = await seed_users(session, role_map)
    await seed_business_data(session, user_map)
    await session.commit()
    logger.info("database_seed_completed")


async def _run_cli() -> None:
    async with async_session_factory() as session:
        await seed_database(session)


if __name__ == "__main__":
    asyncio.run(_run_cli())
