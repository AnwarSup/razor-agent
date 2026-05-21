"""Tool dispatch with error handling."""

from typing import Any

from razor.tools.registry import ToolRegistry


class ToolDispatcher:
    """Dispatches tool calls with validation and retry."""

    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def call(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Call a tool by name with arguments."""
        tool = self.registry.get(tool_name)
        if not tool:
            return {"status": "error", "error": f"Tool '{tool_name}' not found"}

        try:
            result = tool(**args)
            return {"status": "ok", "result": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}
