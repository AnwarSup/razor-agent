"""Provider catalog — config-driven provider registration.

Loads provider definitions from YAML config files or dicts,
auto-discovers available providers, and registers them.

Usage:
    from razor.providers.catalog import ProviderCatalog
    catalog = ProviderCatalog(engine.provider_registry)
    catalog.load_from_config(config)
    catalog.load_from_file("~/.config/razor/providers.yaml")
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from razor.providers.factory import ProviderFactory


class ProviderCatalog:
    """Config-driven provider registration.

    Reads provider definitions from:
    1. A config object (YAML-backed)
    2. A standalone YAML file
    3. Environment variables (via ProviderFactory.from_env)

    Provider config format (YAML):
        providers:
          - name: openai
            kind: openai
            api_key: ${OPENAI_API_KEY}
            model: gpt-4o
            is_free: false
          - name: mimo-free
            kind: mimo
            api_key: ${MIMO_API_KEY}
            model: mimo-v2.5-pro
            is_free: true
    """

    def __init__(self, provider_registry):
        self.registry = provider_registry
        self._loaded_from: list[str] = []

    def load_from_config(self, config) -> int:
        """Load providers from a RazorConfig object.

        Returns:
            Number of providers registered.
        """
        count = 0
        for pc in getattr(config, "providers", []) or []:
            provider = self._create_provider(pc)
            if provider:
                self.registry.register(provider)
                count += 1
        if count > 0:
            self._loaded_from.append("config")
        return count

    def load_from_file(self, path: str | Path) -> int:
        """Load providers from a YAML file.

        Returns:
            Number of providers registered.
        """
        import yaml

        path = Path(path).expanduser()
        if not path.exists():
            return 0

        with open(path) as f:
            data = yaml.safe_load(f) or {}

        providers = data.get("providers", [])
        count = 0
        for pc in providers:
            # Resolve ${ENV_VAR} references
            if isinstance(pc.get("api_key"), str) and pc["api_key"].startswith("${"):
                env_var = pc["api_key"][2:-1]
                pc["api_key"] = os.environ.get(env_var, "")

            provider = self._create_provider_from_dict(pc)
            if provider:
                self.registry.register(provider)
                count += 1

        if count > 0:
            self._loaded_from.append(str(path))
        return count

    def load_from_env(self) -> int:
        """Auto-discover providers from environment variables.

        Returns:
            Number of providers registered.
        """
        count = 0
        for p in ProviderFactory.from_env():
            if not self.registry.get(p.name):
                self.registry.register(p)
                count += 1
        if count > 0:
            self._loaded_from.append("env")
        return count

    def list_available(self) -> list[dict[str, Any]]:
        """List all registered providers with availability status."""
        result = []
        for p in self.registry.list():
            result.append({
                "name": p.name,
                "kind": p.kind,
                "model": p.model or "-",
                "available": p.is_available(),
                "free": p.is_free,
            })
        return result

    def summary(self) -> dict[str, Any]:
        """Summary of loaded providers."""
        all_providers = self.registry.list()
        available = [p for p in all_providers if p.is_available()]
        return {
            "total": len(all_providers),
            "available": len(available),
            "free": sum(1 for p in all_providers if p.is_free),
            "loaded_from": self._loaded_from,
        }

    def _create_provider(self, pc):
        """Create provider from config object."""
        name = getattr(pc, "name", "")
        if not name:
            return None

        kind = getattr(pc, "kind", name)
        api_key = getattr(pc, "api_key", "")
        model = getattr(pc, "model", None)
        is_free = getattr(pc, "is_free", False)

        return self._create_from_attrs(name, kind, api_key, model, is_free)

    def _create_provider_from_dict(self, pc: dict) -> Any:
        """Create provider from dict."""
        name = pc.get("name", "")
        if not name:
            return None

        kind = pc.get("kind", name)
        api_key = pc.get("api_key", "")
        model = pc.get("model")
        is_free = pc.get("is_free", False)

        return self._create_from_attrs(name, kind, api_key, model, is_free)

    def _create_from_attrs(self, name: str, kind: str, api_key: str, model: str | None, is_free: bool):
        """Instantiate a provider by kind."""
        try:
            if kind in ("mimo", "mimo-v2.5-pro"):
                from razor.providers.llm.mimo import MiMoProvider
                return MiMoProvider(api_key=api_key, is_free=is_free)
            elif kind == "openai":
                from razor.providers.llm.openai import OpenAIProvider
                return OpenAIProvider(api_key=api_key, model=model)
            elif kind == "anthropic":
                from razor.providers.llm.anthropic import AnthropicProvider
                return AnthropicProvider(api_key=api_key, model=model)
            elif kind == "gemini":
                from razor.providers.llm.gemini import GeminiProvider
                return GeminiProvider(api_key=api_key, model=model)
            elif kind == "cohere":
                from razor.providers.llm.cohere import CohereProvider
                return CohereProvider(api_key=api_key, model=model)
            elif kind == "openai_compat":
                from razor.providers.llm.openai_compat import OpenAICompatProvider
                return OpenAICompatProvider(api_key=api_key, model=model, base_url="")
            else:
                # Unknown kind — try factory
                return None
        except Exception:
            return None
