"""Provider factory — auto-detect and instantiate from env/config."""

from __future__ import annotations

import os
import re
from typing import Any

_ENV_REF_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def _resolve_secret(value: Any) -> Any:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    match = _ENV_REF_RE.match(value.strip())
    if match:
        return os.environ.get(match.group(1)) or None
    return value



from razor.providers.base import BaseProvider
from razor.providers.llm.openai_compat import OpenAICompatibleProvider
from razor.providers.llm.anthropic import AnthropicProvider
from razor.providers.llm.mimo import MiMoProvider
from razor.providers.llm.gemini import GeminiProvider
from razor.providers.llm.cohere import CohereProvider


class ProviderFactory:
    """Auto-detect and create providers from environment or config."""

    @staticmethod
    def from_env() -> list[BaseProvider]:
        """Create providers from environment variables."""
        providers: list[BaseProvider] = []

        # OpenAI (or any OpenAI-compatible endpoint via OPENAI_BASE_URL)
        if os.environ.get("OPENAI_API_KEY"):
            providers.append(OpenAICompatibleProvider(
                api_key=os.environ.get("OPENAI_API_KEY"),
                base_url=os.environ.get("OPENAI_BASE_URL"),
                model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
                provider_name="openai",
                priority=2,
                cost_per_1k_tokens=0.15,
                intelligence=0.92,
            ))

        # Anthropic
        if os.environ.get("ANTHROPIC_API_KEY"):
            providers.append(AnthropicProvider(
                api_key=os.environ.get("ANTHROPIC_API_KEY"),
                model=os.environ.get("ANTHROPIC_MODEL", "claude-3-5-sonnet-20240620"),
                priority=3,
                cost_per_1k_tokens=3.0,
                intelligence=0.96,
            ))

        # FreeModel (OpenAI-compatible, free)
        if os.environ.get("FREEMODEL_API_KEY"):
            providers.append(OpenAICompatibleProvider(
                api_key=os.environ.get("FREEMODEL_API_KEY"),
                base_url="https://api.freemodel.dev/v1",
                model=os.environ.get("FREEMODEL_MODEL", "gpt-5.4-mini"),
                provider_name="freemodel",
                priority=1,
                cost_per_1k_tokens=0.0,
                intelligence=0.85,
                is_free=True,
            ))

        # FreeModel Claude Code (Anthropic-compatible, free)
        if os.environ.get("FREEMODEL_API_KEY"):
            providers.append(AnthropicProvider(
                api_key=os.environ.get("FREEMODEL_API_KEY"),
                base_url="https://cc.freemodel.dev",
                model=os.environ.get("FREEMODEL_CLAUDE_MODEL", "claude-sonnet-4-5"),
                priority=2,
                cost_per_1k_tokens=0.0,
                intelligence=0.92,
                is_free=True,
                provider_name="freemodel-claude",
            ))

        # Google Gemini
        if os.environ.get("GEMINI_API_KEY"):
            providers.append(GeminiProvider(
                api_key=os.environ.get("GEMINI_API_KEY"),
                model=os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
                priority=2,
            ))

        # Cohere
        if os.environ.get("COHERE_API_KEY"):
            providers.append(CohereProvider(
                api_key=os.environ.get("COHERE_API_KEY"),
                model=os.environ.get("COHERE_MODEL", "command-r-plus"),
                priority=3,
            ))

        # Mimo (free)
        if os.environ.get("MIMO_API_KEY") or os.environ.get("MIMO_FREE"):
            providers.append(MiMoProvider(
                api_key=os.environ.get("MIMO_API_KEY"),
                base_url=os.environ.get("MIMO_BASE_URL"),
                model=os.environ.get("MIMO_MODEL", "mi-mo-v2.5"),
                is_free=bool(os.environ.get("MIMO_FREE")),
            ))

        # Fallback: free Mimo
        if not providers:
            providers.append(MiMoProvider(is_free=True))

        return providers

    @staticmethod
    def from_config(config: Any) -> list[BaseProvider]:
        """Create providers from config object."""
        providers: list[BaseProvider] = []
        provider_configs = getattr(config, "providers", []) or []

        for pc in provider_configs:
            if not getattr(pc, "enabled", True):
                continue

            kind = getattr(pc, "kind", "llm")
            name = getattr(pc, "name", "unknown")

            if kind != "llm":
                continue

            extra = getattr(pc, "extra", {}) or {}
            api_format = str(extra.get("api_format", "")).lower()
            lname = name.lower()
            api_key = _resolve_secret(getattr(pc, "api_key", None))
            base_url = _resolve_secret(getattr(pc, "base_url", None))
            model = _resolve_secret(getattr(pc, "model", None))

            if api_format == "anthropic" or name == "anthropic" or "claude" in lname:
                providers.append(AnthropicProvider(
                    api_key=api_key,
                    base_url=base_url,
                    model=model or extra.get("fallback_model") or "claude-3-5-sonnet-20240620",
                    provider_name=name,
                    priority=getattr(pc, "priority", 3),
                    cost_per_1k_tokens=extra.get("cost_per_1k_tokens", 3.0),
                    intelligence=extra.get("intelligence", 0.96),
                    is_free=getattr(pc, "is_free", False),
                ))
            elif api_format == "openai" or name == "openai" or "openai" in lname or "freemodel" in lname:
                providers.append(OpenAICompatibleProvider(
                    api_key=api_key,
                    base_url=base_url,
                    model=model or extra.get("fallback_model") or "gpt-4o-mini",
                    provider_name=name,
                    priority=getattr(pc, "priority", 2),
                    cost_per_1k_tokens=extra.get("cost_per_1k_tokens", 0.15),
                    intelligence=extra.get("intelligence", 0.85),
                    is_free=getattr(pc, "is_free", False),
                ))
            elif name == "mimo" or "mimo" in lname:
                providers.append(MiMoProvider(
                    api_key=api_key,
                    base_url=base_url,
                    model=model or extra.get("fallback_model") or "mi-mo-v2.5",
                    is_free=getattr(pc, "is_free", False),
                ))

        return providers
