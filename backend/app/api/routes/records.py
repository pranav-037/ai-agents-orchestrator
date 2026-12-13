from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AuditLog, Customer, Invoice, User
from app.database.session import get_db_session
from app.schemas.domain import AuditLogSummary, CustomerSummary, InvoiceSummary
from app.security.dependencies import require_permission
from app.security.rbac import Permission

router = APIRouter(tags=["records"])


@router.get("/customers", response_model=list[CustomerSummary], summary="List customers")
async def list_customers(
    _user: Annotated[User, Depends(require_permission(Permission.RECORDS_READ))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CustomerSummary]:
    """List customer records. Requires 'records:read'."""
    result = await session.execute(
        select(Customer).order_by(Customer.customer_code).offset(offset).limit(limit)
    )
    return [CustomerSummary.model_validate(c) for c in result.scalars().all()]


@router.get("/invoices", response_model=list[InvoiceSummary], summary="List invoices")
async def list_invoices(
    _user: Annotated[User, Depends(require_permission(Permission.INVOICES_READ))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[InvoiceSummary]:
    """List invoices with optional status filter. Requires 'invoices:read'."""
    stmt = select(Invoice).order_by(Invoice.due_date.desc())
    if status_filter:
        stmt = stmt.where(Invoice.status == status_filter)
    result = await session.execute(stmt.offset(offset).limit(limit))
    return [InvoiceSummary.model_validate(inv) for inv in result.scalars().all()]


@router.get("/audit-logs", response_model=list[AuditLogSummary], summary="List audit logs")
async def list_audit_logs(
    _user: Annotated[User, Depends(require_permission(Permission.AUDIT_READ))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    event_type: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditLogSummary]:
    """List security and governance audit logs. Requires 'audit:read'."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
    if event_type:
        stmt = stmt.where(AuditLog.event_type == event_type)
    result = await session.execute(stmt.offset(offset).limit(limit))
    return [AuditLogSummary.model_validate(entry) for entry in result.scalars().all()]
