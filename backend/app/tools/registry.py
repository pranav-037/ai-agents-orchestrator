import asyncio
import time
from typing import Any

from fastapi import status
from pydantic import BaseModel, ValidationError

from app.core.errors import AppError
from app.database.models import AuditLog, User
from app.observability.logging import get_correlation_id, get_logger
from app.observability.tracing import record_span
from app.security.rbac import get_permissions_for_role
from app.tools.base import (
    ToolApprovalRequiredError,
    ToolContext,
    ToolDefinition,
    ToolError,
    ToolExecutionError,
    ToolNotFoundError,
    ToolOutputValidationError,
    ToolPermissionError,
    ToolTimeoutError,
    ToolValidationError,
)

logger = get_logger(__name__)


class ToolRegistry:
    """Central typed registry enforcing validation, RBAC, approval, timeout, and audit."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        """Register a tool definition with a unique name."""
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered.")
        self._tools[tool.name] = tool

    def get(self, tool_name: str) -> ToolDefinition:
        """Return a registered tool or raise ToolNotFoundError."""
        tool = self._tools.get(tool_name)
        if tool is None:
            raise ToolNotFoundError(tool_name)
        return tool

    def list_tools(self) -> list[ToolDefinition]:
        """Return all registered tool definitions sorted by name."""
        return [self._tools[name] for name in sorted(self._tools)]

    def to_openai_tool_specs(self, user: User) -> list[dict[str, Any]]:
        """Export permitted tools in OpenAI-compatible function-calling format."""
        role_name = user.role.name if user.role else ""
        stored_perms = user.role.permissions if user.role else []
        effective_perms = get_permissions_for_role(role_name, stored_perms)

        specs: list[dict[str, Any]] = []
        for tool in self.list_tools():
            required = {p.value for p in tool.required_permissions}
            if not required.issubset(effective_perms):
                continue
            specs.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema.model_json_schema(),
                    },
                }
            )
        return specs

    async def execute(
        self,
        tool_name: str,
        raw_arguments: dict[str, Any] | BaseModel,
        context: ToolContext,
    ) -> BaseModel:
        """Execute a registered tool with full 7-step security enforcement."""
        tool = self.get(tool_name)

        # 1. Validate arguments
        try:
            args_dict = (
                raw_arguments.model_dump()
                if isinstance(raw_arguments, BaseModel)
                else raw_arguments
            )
            validated_input = tool.input_schema.model_validate(args_dict)
        except ValidationError as exc:
            raise ToolValidationError(tool_name, str(exc)) from exc

        # 2. Identify authenticated user
        user = context.user
        if user is None or not user.is_active:
            raise AppError(
                code="USER_INACTIVE_OR_NOT_FOUND",
                message="Authenticated active user is required to execute tools.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        # 3. Check user permissions
        role_name = user.role.name if user.role else ""
        stored_perms = user.role.permissions if user.role else []
        effective_perms = get_permissions_for_role(role_name, stored_perms)
        missing_perms = [
            p.value for p in tool.required_permissions if p.value not in effective_perms
        ]
        if missing_perms:
            logger.warning(
                "tool_access_denied",
                tool_name=tool_name,
                user_id=str(user.id),
                role=role_name,
                missing_permissions=missing_perms,
            )
            await self._record_audit(
                context=context,
                event_type="access_denied",
                tool_name=tool_name,
                details={"role": role_name, "missing_permissions": missing_perms},
            )
            raise ToolPermissionError(tool_name, role_name, missing_perms)

        # 4. Check approval requirements
        if tool.requires_approval and not context.approval_granted:
            await self._record_audit(
                context=context,
                event_type="tool_approval_blocked",
                tool_name=tool_name,
                details={"reason": "approval_required"},
            )
            raise ToolApprovalRequiredError(tool_name)

        # 5. Execute handler with bounded timeout
        started = time.perf_counter()
        try:
            raw_output = await asyncio.wait_for(
                tool.handler(validated_input, context),
                timeout=tool.timeout_seconds,
            )
        except TimeoutError as exc:
            duration_ms = max(int((time.perf_counter() - started) * 1000), 0)
            record_span(
                span_type="tool",
                name=tool_name,
                duration_ms=duration_ms,
                status="error",
                metadata={"error": "timeout"},
            )
            logger.error("tool_timeout", tool_name=tool_name, timeout=tool.timeout_seconds)
            await self._record_audit(
                context=context,
                event_type="tool_failed",
                tool_name=tool_name,
                details={"error": "timeout", "timeout_seconds": tool.timeout_seconds},
            )
            raise ToolTimeoutError(tool_name, tool.timeout_seconds) from exc
        except ToolError as exc:
            duration_ms = max(int((time.perf_counter() - started) * 1000), 0)
            record_span(
                span_type="tool",
                name=tool_name,
                duration_ms=duration_ms,
                status="error",
                metadata={"error": exc.code},
            )
            raise
        except AppError as exc:
            duration_ms = max(int((time.perf_counter() - started) * 1000), 0)
            record_span(
                span_type="tool",
                name=tool_name,
                duration_ms=duration_ms,
                status="error",
                metadata={"error": exc.code},
            )
            raise
        except Exception as exc:
            duration_ms = max(int((time.perf_counter() - started) * 1000), 0)
            record_span(
                span_type="tool",
                name=tool_name,
                duration_ms=duration_ms,
                status="error",
                metadata={"error": str(exc)},
            )
            logger.exception("tool_execution_failed", tool_name=tool_name, error=str(exc))
            await self._record_audit(
                context=context,
                event_type="tool_failed",
                tool_name=tool_name,
                details={"error": str(exc)},
            )
            raise ToolExecutionError(tool_name, str(exc)) from exc

        duration_ms = max(int((time.perf_counter() - started) * 1000), 0)

        # 6. Validate returned result
        try:
            output_dict = (
                raw_output.model_dump() if isinstance(raw_output, BaseModel) else raw_output
            )
            validated_output = tool.output_schema.model_validate(output_dict)
        except ValidationError as exc:
            logger.error("tool_output_invalid", tool_name=tool_name, error=str(exc))
            raise ToolOutputValidationError(tool_name, str(exc)) from exc

        # 7. Record execution event
        record_span(
            span_type="tool",
            name=tool_name,
            duration_ms=duration_ms,
            status="ok",
            metadata={"category": tool.category},
        )
        await self._record_audit(
            context=context,
            event_type="tool_executed",
            tool_name=tool_name,
            details={"category": tool.category, "requires_approval": tool.requires_approval},
        )
        return validated_output

    async def _record_audit(
        self,
        context: ToolContext,
        event_type: str,
        tool_name: str,
        details: dict[str, Any],
    ) -> None:
        async with context.session_lock:
            try:
                entry = AuditLog(
                    run_id=context.run_id,
                    actor_user_id=context.user.id,
                    actor_type="user",
                    event_type=event_type,
                    resource_type="tool",
                    resource_id=tool_name,
                    details=details,
                    correlation_id=context.correlation_id or get_correlation_id(),
                )
                context.session.add(entry)
                await context.session.commit()
            except Exception as exc:
                # Never mask the original tool error if DB is unavailable during audit write
                await context.session.rollback()
                logger.warning("tool_audit_log_failed", tool_name=tool_name, error=str(exc))
