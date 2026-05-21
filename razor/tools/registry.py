"""Tool registry for agent tool-use."""

from __future__ import annotations

from typing import Any, Callable


class ToolRegistry:
    """Registry of callable tools for agent execution."""

    def __init__(self):
        self._tools: dict[str, Callable] = {}
        self._schemas: dict[str, dict] = {}

    def register(self, name: str, fn: Callable, schema: dict | None = None) -> None:
        """Register a tool with optional JSON schema."""
        self._tools[name] = fn
        self._schemas[name] = schema or {}

    def get(self, name: str) -> Callable | None:
        return self._tools.get(name)

    def get_schema(self, name: str) -> dict:
        return self._schemas.get(name, {})

    def list(self) -> list[str]:
        return list(self._tools.keys())
