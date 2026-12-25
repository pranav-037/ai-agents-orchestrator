import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.database.models import Invoice
from app.integrations.actions import ConfigurableEmailProvider, ConfigurableTicketProvider
from app.security.rbac import Permission
from app.tools.base import ToolContext, ToolDefinition, ToolExecutionError

# --- 1. draft_email (non-mutating preview) ---


class DraftEmailInput(BaseModel):
    recipient_email: EmailStr
    subject: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=5, max_length=10000)
    customer_name: str | None = Field(default=None, max_length=255)


class DraftEmailOutput(BaseModel):
    draft_id: str
    recipient_email: EmailStr
    subject: str
    body: str
    requires_send_approval: bool = True
    status: str = "drafted"


async def _handle_draft_email(args: DraftEmailInput, _context: ToolContext) -> DraftEmailOutput:
    return DraftEmailOutput(
        draft_id=f"draft-{uuid.uuid4()}",
        recipient_email=args.recipient_email,
        subject=args.subject.strip(),
        body=args.body.strip(),
        requires_send_approval=True,
        status="drafted",
    )


# --- 2. send_customer_email (requires approval) ---


class SendCustomerEmailInput(BaseModel):
    customer_id: str | None = None
    recipient_email: EmailStr
    subject: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=5, max_length=10000)
    draft_id: str | None = None
    idempotency_key: str = Field(min_length=8, max_length=128)


class SendCustomerEmailOutput(BaseModel):
    delivery_id: str
    recipient_email: EmailStr
    provider: str
    status: Literal["sent"]
    sent_at: datetime


async def _handle_send_customer_email(
    args: SendCustomerEmailInput, context: ToolContext
) -> SendCustomerEmailOutput:
    provider = context.email_provider or ConfigurableEmailProvider(get_settings())
    result = await provider.send_email(
        recipient_email=str(args.recipient_email),
        subject=args.subject,
        body=args.body,
        idempotency_key=args.idempotency_key,
    )
    return SendCustomerEmailOutput.model_validate(result)


# --- 3. create_support_ticket (requires approval) ---


class CreateSupportTicketInput(BaseModel):
    customer_id: str | None = None
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=5000)
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    idempotency_key: str = Field(min_length=8, max_length=128)


class CreateSupportTicketOutput(BaseModel):
    ticket_id: str
    title: str
    priority: str
    provider: str
    status: Literal["created"]
    created_at: datetime


async def _handle_create_support_ticket(
    args: CreateSupportTicketInput, context: ToolContext
) -> CreateSupportTicketOutput:
    provider = context.ticket_provider or ConfigurableTicketProvider(get_settings())
    result = await provider.create_ticket(
        title=args.title,
        description=args.description,
        priority=args.priority,
        customer_id=args.customer_id,
        idempotency_key=args.idempotency_key,
    )
    return CreateSupportTicketOutput.model_validate(result)


# --- 4. update_invoice_status (requires approval) ---


ALLOWED_INVOICE_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"open", "void"},
    "open": {"overdue", "in_collection", "disputed", "paid", "void"},
    "overdue": {"in_collection", "disputed", "paid", "void"},
    "in_collection": {"disputed", "paid", "void"},
    "disputed": {"open", "in_collection", "paid", "void"},
    "paid": set(),
    "void": set(),
}


class UpdateInvoiceStatusInput(BaseModel):
    invoice_id: uuid.UUID
    new_status: Literal["open", "overdue", "in_collection", "disputed", "paid", "void"]
    reason: str = Field(min_length=3, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=128)


class UpdateInvoiceStatusOutput(BaseModel):
    invoice_id: uuid.UUID
    previous_status: str
    new_status: str
    updated_at: datetime


async def _handle_update_invoice_status(
    args: UpdateInvoiceStatusInput, context: ToolContext
) -> UpdateInvoiceStatusOutput:
    try:
        async with context.session_lock:
            invoice = await context.session.scalar(
                select(Invoice).where(Invoice.id == args.invoice_id)
            )
            if invoice is None:
                raise ToolExecutionError(
                    "update_invoice_status", f"Invoice '{args.invoice_id}' not found."
                )

            previous_status = invoice.status
            allowed = ALLOWED_INVOICE_TRANSITIONS.get(previous_status, set())
            if args.new_status not in allowed:
                raise ToolExecutionError(
                    "update_invoice_status",
                    f"Invalid status transition from '{previous_status}' to '{args.new_status}'.",
                )

            invoice.status = args.new_status
            await context.session.commit()
            await context.session.refresh(invoice)
    except ToolExecutionError:
        raise
    except SQLAlchemyError as exc:
        await context.session.rollback()
        raise ToolExecutionError("update_invoice_status", f"Database error: {exc}") from exc

    return UpdateInvoiceStatusOutput(
        invoice_id=invoice.id,
        previous_status=previous_status,
        new_status=invoice.status,
        updated_at=invoice.updated_at,
    )


ACTION_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        name="draft_email",
        description="Create a non-mutating email draft preview for human review prior to sending.",
        category="action",
        input_schema=DraftEmailInput,
        output_schema=DraftEmailOutput,
        required_permissions=(Permission.WORKFLOWS_RUN,),
        requires_approval=False,
        timeout_seconds=10.0,
        handler=_handle_draft_email,
    ),
    ToolDefinition(
        name="send_customer_email",
        description="Send an approved email to a customer through the configured email provider.",
        category="action",
        input_schema=SendCustomerEmailInput,
        output_schema=SendCustomerEmailOutput,
        required_permissions=(Permission.ACTIONS_EXECUTE,),
        requires_approval=True,
        timeout_seconds=20.0,
        handler=_handle_send_customer_email,
    ),
    ToolDefinition(
        name="create_support_ticket",
        description="Create an approved support ticket through the configured ticket provider.",
        category="action",
        input_schema=CreateSupportTicketInput,
        output_schema=CreateSupportTicketOutput,
        required_permissions=(Permission.ACTIONS_EXECUTE,),
        requires_approval=True,
        timeout_seconds=20.0,
        handler=_handle_create_support_ticket,
    ),
    ToolDefinition(
        name="update_invoice_status",
        description="Update an authorized invoice status in PostgreSQL after human approval.",
        category="action",
        input_schema=UpdateInvoiceStatusInput,
        output_schema=UpdateInvoiceStatusOutput,
        required_permissions=(Permission.ACTIONS_EXECUTE,),
        requires_approval=True,
        timeout_seconds=10.0,
        handler=_handle_update_invoice_status,
    ),
]
