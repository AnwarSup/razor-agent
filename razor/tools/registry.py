"""Tool registry for agent tool-use."""

from __future__ import annotations

import inspect
from typing import Any, Callable


class ToolRegistry:
    """Registry of callable tools for agent execution.

    Supports:
      - register(name, fn, schema): bind a callable + JSON schema
      - get(name): callable lookup
      - get_schema(name): JSON schema lookup
      - describe(): list of {name, description, schema} for LLM tool exposure
      - call(name, args): safe invoke with exception capture, returns
        {"ok": bool, "output": Any, "error": str | None}
    """

    def __init__(self):
        self._tools: dict[str, Callable] = {}
        self._schemas: dict[str, dict] = {}
        self._descriptions: dict[str, str] = {}

    def register(self, name: str, fn: Callable, schema: dict | None = None, description: str | None = None) -> None:
        """Register a tool with optional JSON schema + description."""
        self._tools[name] = fn
        self._schemas[name] = schema or {}
        self._descriptions[name] = description or (inspect.getdoc(fn) or "").strip().split("\n")[0]

    def get(self, name: str) -> Callable | None:
        return self._tools.get(name)

    def get_schema(self, name: str) -> dict:
        return self._schemas.get(name, {})

    def get_description(self, name: str) -> str:
        return self._descriptions.get(name, "")

    def list(self) -> list[str]:
        return list(self._tools.keys())

    def describe(self) -> list[dict[str, Any]]:
        """Return list of tool descriptors for LLM exposure."""
        return [
            {
                "name": name,
                "description": self._descriptions.get(name, ""),
                "schema": self._schemas.get(name, {}),
            }
            for name in self._tools
        ]

    def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Invoke a tool by name with kwargs. Returns a structured result.

        Result shape:
          {"ok": True, "output": <result>, "error": None}
          {"ok": False, "output": None, "error": "<msg>"}
        """
        args = args or {}
        fn = self._tools.get(name)
        if fn is None:
            return {"ok": False, "output": None, "error": f"tool_not_found: {name}"}
        try:
            output = fn(**args) if isinstance(args, dict) else fn(args)
            return {"ok": True, "output": output, "error": None}
        except TypeError as e:
            return {"ok": False, "output": None, "error": f"tool_arg_error: {e}"}
        except Exception as e:
            return {"ok": False, "output": None, "error": f"tool_runtime_error: {type(e).__name__}: {e}"}
