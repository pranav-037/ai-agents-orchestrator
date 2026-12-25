import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.database.models import User
from app.integrations.actions import EmailProvider, TicketProvider
from app.integrations.llm_gateway import LLMGateway
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.security.rbac import Permission


class ToolError(AppError):
    """Base error for tool registry and execution failures."""


class ToolNotFoundError(ToolError):
    """Raised when a requested tool name is not registered."""

    def __init__(self, tool_name: str) -> None:
        super().__init__(
            code="TOOL_NOT_FOUND",
            message=f"Tool '{tool_name}' is not registered.",
            status_code=status.HTTP_404_NOT_FOUND,
        )


class ToolValidationError(ToolError):
    """Raised when tool input arguments fail Pydantic validation."""

    def __init__(self, tool_name: str, detail: str) -> None:
        super().__init__(
            code="TOOL_VALIDATION_ERROR",
            message=f"Invalid arguments for tool '{tool_name}': {detail}",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )


class ToolPermissionError(ToolError):
    """Raised when the authenticated user lacks required tool permissions."""

    def __init__(self, tool_name: str, role_name: str, missing: list[str]) -> None:
        super().__init__(
            code="PERMISSION_DENIED",
            message=(
                f"Role '{role_name}' lacks permissions {missing} required for tool '{tool_name}'."
            ),
            status_code=status.HTTP_403_FORBIDDEN,
        )


class ToolApprovalRequiredError(ToolError):
    """Raised when a tool requires explicit human approval before execution."""

    def __init__(self, tool_name: str) -> None:
        super().__init__(
            code="APPROVAL_REQUIRED",
            message=f"Tool '{tool_name}' requires explicit human approval before execution.",
            status_code=status.HTTP_403_FORBIDDEN,
        )


class ToolTimeoutError(ToolError):
    """Raised when a tool handler exceeds its configured timeout."""

    def __init__(self, tool_name: str, timeout_seconds: float) -> None:
        super().__init__(
            code="TOOL_TIMEOUT",
            message=f"Tool '{tool_name}' timed out after {timeout_seconds}s.",
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
        )


class ToolOutputValidationError(ToolError):
    """Raised when a tool handler returns an output violating its output schema."""

    def __init__(self, tool_name: str, detail: str) -> None:
        super().__init__(
            code="TOOL_OUTPUT_INVALID",
            message=f"Tool '{tool_name}' returned malformed output: {detail}",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


class ToolExecutionError(ToolError):
    """Raised when a tool handler fails during execution (e.g., DB failure)."""

    def __init__(self, tool_name: str, detail: str) -> None:
        super().__init__(
            code="TOOL_EXECUTION_ERROR",
            message=f"Tool '{tool_name}' failed: {detail}",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@dataclass(slots=True)
class ToolContext:
    """Execution context passed to every controlled tool."""

    user: User
    session: AsyncSession
    llm_gateway: LLMGateway | None = None
    knowledge_client: NexusKnowledgeClient | None = None
    email_provider: EmailProvider | None = None
    ticket_provider: TicketProvider | None = None
    run_id: uuid.UUID | None = None
    approval_granted: bool = False
    correlation_id: str | None = None
    knowledge_bearer_token: str | None = None
    session_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


ToolHandler = Callable[[Any, ToolContext], Awaitable[Any]]


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """Metadata and execution contract for a registered tool."""

    name: str
    description: str
    category: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    required_permissions: tuple[Permission, ...]
    requires_approval: bool
    timeout_seconds: float
    handler: ToolHandler
