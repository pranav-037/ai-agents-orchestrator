import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class CustomerSummary(BaseModel):
    """Customer record schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_code: str
    name: str
    contact_email: str
    tier: str
    status: str


class InvoiceSummary(BaseModel):
    """Invoice record schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_id: uuid.UUID
    invoice_number: str
    amount: Decimal
    currency: str
    status: str
    issued_date: date
    due_date: date


class AuditLogSummary(BaseModel):
    """Audit log entry schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    actor_type: str
    event_type: str
    resource_type: str
    resource_id: str
    details: dict
    correlation_id: str | None
    created_at: datetime
