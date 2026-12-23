import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.database.models import Customer, Invoice, Payment
from app.security.rbac import Permission
from app.tools.base import ToolContext, ToolDefinition, ToolExecutionError

# --- 1. get_overdue_invoices ---


class GetOverdueInvoicesInput(BaseModel):
    customer_id: uuid.UUID | None = None
    min_days_overdue: int = Field(default=0, ge=0, le=3650)
    limit: int = Field(default=25, ge=1, le=100)


class OverdueInvoiceItem(BaseModel):
    invoice_id: uuid.UUID
    invoice_number: str
    customer_id: uuid.UUID
    customer_name: str
    amount: Decimal
    currency: str
    due_date: date
    days_overdue: int


class GetOverdueInvoicesOutput(BaseModel):
    invoices: list[OverdueInvoiceItem]
    total_overdue_amount: Decimal
    count: int


async def _handle_get_overdue_invoices(
    args: GetOverdueInvoicesInput, context: ToolContext
) -> GetOverdueInvoicesOutput:
    today = date.today()
    try:
        stmt = (
            select(Invoice, Customer.name)
            .join(Customer, Invoice.customer_id == Customer.id)
            .where(Invoice.status == "overdue")
            .order_by(Invoice.due_date.asc())
            .limit(args.limit)
        )
        if args.customer_id is not None:
            stmt = stmt.where(Invoice.customer_id == args.customer_id)

        async with context.session_lock:
            rows = (await context.session.execute(stmt)).all()
    except SQLAlchemyError as exc:
        raise ToolExecutionError("get_overdue_invoices", f"Database error: {exc}") from exc

    items: list[OverdueInvoiceItem] = []
    total = Decimal("0.00")
    for invoice, customer_name in rows:
        days_overdue = max((today - invoice.due_date).days, 0)
        if days_overdue < args.min_days_overdue:
            continue
        items.append(
            OverdueInvoiceItem(
                invoice_id=invoice.id,
                invoice_number=invoice.invoice_number,
                customer_id=invoice.customer_id,
                customer_name=customer_name,
                amount=invoice.amount,
                currency=invoice.currency,
                due_date=invoice.due_date,
                days_overdue=days_overdue,
            )
        )
        total += invoice.amount

    return GetOverdueInvoicesOutput(invoices=items, total_overdue_amount=total, count=len(items))


# --- 2. get_customer_details ---


class GetCustomerDetailsInput(BaseModel):
    customer_id: uuid.UUID | None = None
    customer_code: str | None = Field(default=None, min_length=2, max_length=32)

    @model_validator(mode="after")
    def _require_identifier(self) -> "GetCustomerDetailsInput":
        if self.customer_id is None and self.customer_code is None:
            raise ValueError("Either customer_id or customer_code must be provided.")
        return self


class CustomerDetailsRecord(BaseModel):
    id: uuid.UUID
    customer_code: str
    name: str
    contact_email: str
    tier: str
    status: str


class GetCustomerDetailsOutput(BaseModel):
    found: bool
    customer: CustomerDetailsRecord | None = None


async def _handle_get_customer_details(
    args: GetCustomerDetailsInput, context: ToolContext
) -> GetCustomerDetailsOutput:
    try:
        stmt = select(Customer)
        if args.customer_id is not None:
            stmt = stmt.where(Customer.id == args.customer_id)
        else:
            stmt = stmt.where(Customer.customer_code == args.customer_code)
        async with context.session_lock:
            customer = (await context.session.execute(stmt)).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise ToolExecutionError("get_customer_details", f"Database error: {exc}") from exc

    if customer is None:
        return GetCustomerDetailsOutput(found=False, customer=None)

    return GetCustomerDetailsOutput(
        found=True,
        customer=CustomerDetailsRecord(
            id=customer.id,
            customer_code=customer.customer_code,
            name=customer.name,
            contact_email=customer.contact_email,
            tier=customer.tier,
            status=customer.status,
        ),
    )


# --- 3. get_invoice_summary ---


class GetInvoiceSummaryInput(BaseModel):
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = Field(default=None, min_length=2, max_length=64)

    @model_validator(mode="after")
    def _require_identifier(self) -> "GetInvoiceSummaryInput":
        if self.invoice_id is None and self.invoice_number is None:
            raise ValueError("Either invoice_id or invoice_number must be provided.")
        return self


class GetInvoiceSummaryOutput(BaseModel):
    found: bool
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None
    customer_id: uuid.UUID | None = None
    customer_name: str | None = None
    amount: Decimal | None = None
    paid_amount: Decimal | None = None
    remaining_amount: Decimal | None = None
    currency: str | None = None
    status: str | None = None
    issued_date: date | None = None
    due_date: date | None = None


async def _handle_get_invoice_summary(
    args: GetInvoiceSummaryInput, context: ToolContext
) -> GetInvoiceSummaryOutput:
    try:
        stmt = select(Invoice, Customer.name).join(Customer, Invoice.customer_id == Customer.id)
        if args.invoice_id is not None:
            stmt = stmt.where(Invoice.id == args.invoice_id)
        else:
            stmt = stmt.where(Invoice.invoice_number == args.invoice_number)
        async with context.session_lock:
            row = (await context.session.execute(stmt)).first()
            if row is None:
                return GetInvoiceSummaryOutput(found=False)

            invoice, customer_name = row
            paid_sum = await context.session.scalar(
                select(func.coalesce(func.sum(Payment.amount), 0)).where(
                    Payment.invoice_id == invoice.id, Payment.status == "settled"
                )
            )
    except SQLAlchemyError as exc:
        raise ToolExecutionError("get_invoice_summary", f"Database error: {exc}") from exc

    paid_dec = Decimal(str(paid_sum or 0))
    remaining = max(invoice.amount - paid_dec, Decimal("0.00"))
    return GetInvoiceSummaryOutput(
        found=True,
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        customer_id=invoice.customer_id,
        customer_name=customer_name,
        amount=invoice.amount,
        paid_amount=paid_dec,
        remaining_amount=remaining,
        currency=invoice.currency,
        status=invoice.status,
        issued_date=invoice.issued_date,
        due_date=invoice.due_date,
    )


# --- 4. calculate_outstanding_amount ---


class CalculateOutstandingAmountInput(BaseModel):
    customer_id: uuid.UUID


class CalculateOutstandingAmountOutput(BaseModel):
    customer_id: uuid.UUID
    customer_name: str
    total_billed: Decimal
    total_paid: Decimal
    outstanding_amount: Decimal
    overdue_invoice_count: int
    currency: str = "USD"


async def _handle_calculate_outstanding_amount(
    args: CalculateOutstandingAmountInput, context: ToolContext
) -> CalculateOutstandingAmountOutput:
    try:
        async with context.session_lock:
            customer = await context.session.scalar(
                select(Customer).where(Customer.id == args.customer_id)
            )
            if customer is None:
                raise ToolExecutionError(
                    "calculate_outstanding_amount", f"Customer '{args.customer_id}' not found."
                )

            total_billed_raw = await context.session.scalar(
                select(func.coalesce(func.sum(Invoice.amount), 0)).where(
                    Invoice.customer_id == args.customer_id,
                    Invoice.status != "void",
                )
            )
            total_paid_raw = await context.session.scalar(
                select(func.coalesce(func.sum(Payment.amount), 0)).where(
                    Payment.customer_id == args.customer_id,
                    Payment.status == "settled",
                )
            )
            overdue_count = await context.session.scalar(
                select(func.count(Invoice.id)).where(
                    Invoice.customer_id == args.customer_id,
                    Invoice.status == "overdue",
                )
            )
    except SQLAlchemyError as exc:
        raise ToolExecutionError("calculate_outstanding_amount", f"Database error: {exc}") from exc

    total_billed = Decimal(str(total_billed_raw or 0))
    total_paid = Decimal(str(total_paid_raw or 0))
    outstanding = max(total_billed - total_paid, Decimal("0.00"))

    return CalculateOutstandingAmountOutput(
        customer_id=customer.id,
        customer_name=customer.name,
        total_billed=total_billed,
        total_paid=total_paid,
        outstanding_amount=outstanding,
        overdue_invoice_count=int(overdue_count or 0),
    )


DATABASE_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        name="get_overdue_invoices",
        description=(
            "Retrieve overdue customer invoices with optional customer filter "
            "and minimum days overdue."
        ),
        category="database",
        input_schema=GetOverdueInvoicesInput,
        output_schema=GetOverdueInvoicesOutput,
        required_permissions=(Permission.INVOICES_READ,),
        requires_approval=False,
        timeout_seconds=10.0,
        handler=_handle_get_overdue_invoices,
    ),
    ToolDefinition(
        name="get_customer_details",
        description="Fetch a single customer's profile by customer_id or customer_code.",
        category="database",
        input_schema=GetCustomerDetailsInput,
        output_schema=GetCustomerDetailsOutput,
        required_permissions=(Permission.RECORDS_READ,),
        requires_approval=False,
        timeout_seconds=10.0,
        handler=_handle_get_customer_details,
    ),
    ToolDefinition(
        name="get_invoice_summary",
        description=(
            "Retrieve invoice details, settled payments, and remaining balance "
            "by invoice_id or invoice_number."
        ),
        category="database",
        input_schema=GetInvoiceSummaryInput,
        output_schema=GetInvoiceSummaryOutput,
        required_permissions=(Permission.INVOICES_READ,),
        requires_approval=False,
        timeout_seconds=10.0,
        handler=_handle_get_invoice_summary,
    ),
    ToolDefinition(
        name="calculate_outstanding_amount",
        description=(
            "Calculate total billed, total paid, outstanding balance, "
            "and overdue count for a customer."
        ),
        category="database",
        input_schema=CalculateOutstandingAmountInput,
        output_schema=CalculateOutstandingAmountOutput,
        required_permissions=(Permission.INVOICES_READ,),
        requires_approval=False,
        timeout_seconds=10.0,
        handler=_handle_calculate_outstanding_amount,
    ),
]
