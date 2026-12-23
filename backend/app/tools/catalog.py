from app.tools.action_tools import ACTION_TOOLS
from app.tools.database_tools import DATABASE_TOOLS
from app.tools.knowledge_tools import KNOWLEDGE_TOOLS
from app.tools.registry import ToolRegistry
from app.tools.reporting_tools import REPORTING_TOOLS


def build_default_registry() -> ToolRegistry:
    """Create and populate the default Nexus Agents ToolRegistry."""
    registry = ToolRegistry()
    for tool in (*DATABASE_TOOLS, *KNOWLEDGE_TOOLS, *REPORTING_TOOLS, *ACTION_TOOLS):
        registry.register(tool)
    return registry
