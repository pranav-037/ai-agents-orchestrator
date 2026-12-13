import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ActionLog, Customer, Invoice, Payment, Role, Task, User
from app.database.seed import seed_database


async def test_repeatable_database_seed(db_session: AsyncSession) -> None:
    """Running seed_database multiple times is idempotent and populates expected records."""
    await seed_database(db_session)
    await seed_database(db_session)

    assert await db_session.scalar(select(func.count(Role.id))) == 4
    assert await db_session.scalar(select(func.count(User.id))) == 4
    assert await db_session.scalar(select(func.count(Customer.id))) == 4
    assert await db_session.scalar(select(func.count(Invoice.id))) == 5
    assert await db_session.scalar(select(func.count(Payment.id))) == 3
    assert await db_session.scalar(select(func.count(Task.id))) == 1


async def test_invoice_negative_amount_constraint(db_session: AsyncSession) -> None:
    """Negative invoice amounts are rejected by database check constraint."""
    await seed_database(db_session)
    customer = await db_session.scalar(select(Customer).limit(1))
    assert customer is not None

    bad_invoice = Invoice(
        customer_id=customer.id,
        invoice_number="INV-BAD-001",
        amount=Decimal("-10.00"),
        currency="USD",
        status="open",
        issued_date=date.today(),
        due_date=date.today(),
    )
    db_session.add(bad_invoice)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_action_log_unique_idempotency_key(db_session: AsyncSession) -> None:
    """Duplicate idempotency_key in action_logs is rejected by unique constraint."""
    key = f"idem-{uuid.uuid4()}"
    db_session.add(
        ActionLog(
            tool_name="send_customer_email",
            idempotency_key=key,
            parameters={"to": "ap@acme.example"},
            status="completed",
        )
    )
    await db_session.commit()

    db_session.add(
        ActionLog(
            tool_name="send_customer_email",
            idempotency_key=key,
            parameters={"to": "ap@acme.example"},
            status="completed",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()
