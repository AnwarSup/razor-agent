"""RazorPlugin — custom provider/tool registration via config or code."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class PluginSpec:
    name: str
    kind: str  # provider | tool
    import_path: str
    enabled: bool = True
    kwargs: dict[str, Any] | None = None


class RazorPluginManager:
    """Loads custom providers/tools from Python import paths."""

    def __init__(self, provider_registry=None, tool_registry=None):
        self.provider_registry = provider_registry
        self.tool_registry = tool_registry
        self.loaded: list[str] = []

    def load_specs(self, specs: list[PluginSpec]) -> list[str]:
        loaded = []
        for spec in specs:
            if not spec.enabled:
                continue
            obj = self._import_object(spec.import_path)
            kwargs = spec.kwargs or {}
            if spec.kind == "provider":
                instance = obj(**kwargs) if callable(obj) else obj
                if self.provider_registry:
                    self.provider_registry.register(instance)
                loaded.append(spec.name)
            elif spec.kind == "tool":
                fn = obj(**kwargs) if self._returns_callable(obj, kwargs) else obj
                if self.tool_registry:
                    self.tool_registry.register(spec.name, fn)
                loaded.append(spec.name)
            else:
                raise ValueError(f"Unknown plugin kind: {spec.kind}")
        self.loaded.extend(loaded)
        return loaded

    def load_from_config(self, config) -> list[str]:
        raw = getattr(config, "plugins", []) or []
        specs = [PluginSpec(**p) if isinstance(p, dict) else p for p in raw]
        return self.load_specs(specs)

    def _import_object(self, import_path: str):
        module_name, obj_name = import_path.split(":", 1)
        module = importlib.import_module(module_name)
        return getattr(module, obj_name)

    def _returns_callable(self, obj: Any, kwargs: dict[str, Any]) -> bool:
        return callable(obj) and bool(kwargs) and not hasattr(obj, "__code__")
