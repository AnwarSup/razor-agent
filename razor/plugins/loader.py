"""Plugin system for Razor Agent — extend without fork.

Scans a plugin directory for Python modules that expose a `register(engine)` function.
Each plugin can register custom providers, tools, or hooks.

Usage:
    from razor.plugins.loader import PluginLoader
    loader = PluginLoader(engine)
    loader.discover("~/.config/razor/plugins")
    loader.load_all()
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any


class PluginInfo:
    """Metadata about a loaded plugin."""

    def __init__(self, name: str, path: Path, version: str = "0.0.1", description: str = ""):
        self.name = name
        self.path = path
        self.version = version
        self.description = description
        self.loaded = False
        self.error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": str(self.path),
            "version": self.version,
            "description": self.description,
            "loaded": self.loaded,
            "error": self.error,
        }


class PluginLoader:
    """Discover and load Razor Agent plugins from a directory.

    Plugin contract:
        Each plugin is a Python file (or package) that exposes:
            PLUGIN_NAME: str           — display name
            PLUGIN_VERSION: str        — semver string
            PLUGIN_DESCRIPTION: str    — short description (optional)
            def register(engine) -> None  — called to wire into the engine

    Args:
        engine: The ExecutionEngine instance to pass to plugins.
        plugin_dir: Directory to scan for plugins.
    """

    def __init__(self, engine: Any, plugin_dir: str | Path = "~/.config/razor/plugins"):
        self.engine = engine
        self.plugin_dir = Path(plugin_dir).expanduser()
        self.plugins: dict[str, PluginInfo] = {}
        self._loaded_modules: dict[str, Any] = {}

    def discover(self) -> list[str]:
        """Scan plugin_dir for .py files and __init__.py packages.

        Returns:
            List of discovered plugin names.
        """
        if not self.plugin_dir.exists():
            self.plugin_dir.mkdir(parents=True, exist_ok=True)
            return []

        discovered: list[str] = []

        # Single-file plugins
        for py_file in sorted(self.plugin_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            name = py_file.stem
            info = PluginInfo(name=name, path=py_file)
            self.plugins[name] = info
            discovered.append(name)

        # Package plugins (directories with __init__.py)
        for pkg_dir in sorted(self.plugin_dir.iterdir()):
            if pkg_dir.is_dir() and (pkg_dir / "__init__.py").exists():
                name = pkg_dir.name
                info = PluginInfo(name=name, path=pkg_dir / "__init__.py")
                self.plugins[name] = info
                discovered.append(name)

        return discovered

    def load(self, name: str) -> bool:
        """Load a single plugin by name.

        Returns True if loaded successfully.
        """
        if name not in self.plugins:
            return False

        info = self.plugins[name]
        try:
            spec = importlib.util.spec_from_file_location(f"razor_plugin_{name}", str(info.path))
            if spec is None or spec.loader is None:
                info.error = "could not create module spec"
                return False

            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)

            # Extract metadata
            info.version = getattr(module, "PLUGIN_VERSION", "0.0.1")
            info.description = getattr(module, "PLUGIN_DESCRIPTION", "")

            # Call register(engine) if it exists
            register_fn = getattr(module, "register", None)
            if register_fn and callable(register_fn):
                register_fn(self.engine)

            info.loaded = True
            self._loaded_modules[name] = module
            return True

        except Exception as exc:
            info.error = str(exc)[:200]
            info.loaded = False
            return False

    def load_all(self) -> dict[str, bool]:
        """Discover and load all plugins.

        Returns:
            Dict mapping plugin name → load success.
        """
        self.discover()
        results: dict[str, bool] = {}
        for name in self.plugins:
            results[name] = self.load(name)
        return results

    def list_plugins(self) -> list[dict[str, Any]]:
        """List all discovered plugins with their status."""
        return [info.to_dict() for info in self.plugins.values()]

    def unload(self, name: str) -> bool:
        """Unload a plugin (best-effort — removes from sys.modules)."""
        if name in self._loaded_modules:
            module = self._loaded_modules.pop(name)
            spec_name = getattr(module, "__name__", f"razor_plugin_{name}")
            sys.modules.pop(spec_name, None)
            if name in self.plugins:
                self.plugins[name].loaded = False
            return True
        return False
