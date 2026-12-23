import uuid

from pydantic import BaseModel, EmailStr, Field

from app.security.rbac import Permission
from app.tools.base import ToolContext, ToolDefinition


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
]
