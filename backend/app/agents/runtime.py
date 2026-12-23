from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.integrations.llm_gateway import LLMGateway
from app.tools.base import ToolContext, ToolError
from app.tools.registry import ToolRegistry


@dataclass(slots=True)
class AgentRuntime:
    """Shared runtime dependencies injected into LangGraph agent nodes."""

    tool_registry: ToolRegistry
    tool_context: ToolContext
    llm_gateway: LLMGateway | None = None
    node_timeout_seconds: float = 30.0

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        current_tool_calls: int,
        max_tool_calls: int,
    ) -> BaseModel:
        """Execute a controlled tool while enforcing bounded tool call limits."""
        if current_tool_calls >= max_tool_calls:
            raise ToolError(
                code="MAX_TOOL_CALLS_EXCEEDED",
                message=f"Bounded tool call limit ({max_tool_calls}) reached.",
                status_code=429,
            )
        return await self.tool_registry.execute(tool_name, arguments, self.tool_context)
