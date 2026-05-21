"""Provider factory — auto-detect and instantiate from env/config.

Supports generic provider_type from config (openai-compatible, anthropic, mimo).
API keys resolve from direct value, api_key_ref, or env var.
"""

from __future__ import annotations

import os
from typing import Any

from razor.providers.base import BaseProvider
from razor.providers.llm.openai_compat import OpenAICompatibleProvider
from razor.providers.llm.anthropic import AnthropicProvider
from razor.providers.llm.mimo import MiMoProvider
from razor.security.secrets import read_secret


def _resolve_api_key(pc: Any) -> str | None:
    """Resolve api_key from config or api_key_ref."""
    if pc.api_key:
        return pc.api_key
    if getattr(pc, "api_key_ref", None):
        return read_secret(pc.api_key_ref) or os.environ.get("RAZOR_API_KEY")
    return None


def _build_openai(pc: Any) -> BaseProvider:
    api_key = _resolve_api_key(pc)
    return OpenAICompatibleProvider(
        api_key=api_key,
        base_url=getattr(pc, "base_url", None),
        model=getattr(pc, "model", "gpt-4o-mini"),
        provider_name=getattr(pc, "name", "custom"),
        priority=getattr(pc, "priority", 0),
        cost_per_1k_tokens=getattr(pc, "extra", {}).get("cost_per_1k_tokens", 0.15),
        intelligence=getattr(pc, "extra", {}).get("intelligence", 0.85),
        latency=getattr(pc, "extra", {}).get("latency", 1400),
        is_free=getattr(pc, "is_free", False),
    )


def _build_anthropic(pc: Any) -> BaseProvider:
    api_key = _resolve_api_key(pc)
    return AnthropicProvider(
        api_key=api_key,
        base_url=getattr(pc, "base_url", None),
        model=getattr(pc, "model", "claude-3-5-sonnet-20240620"),
        provider_name=getattr(pc, "name", "custom-anthropic"),
        priority=getattr(pc, "priority", 0),
        cost_per_1k_tokens=getattr(pc, "extra", {}).get("cost_per_1k_tokens", 3.0),
        intelligence=getattr(pc, "extra", {}).get("intelligence", 0.96),
        is_free=getattr(pc, "is_free", False),
    )


def _build_mimo(pc: Any) -> BaseProvider:
    api_key = _resolve_api_key(pc)
    return MiMoProvider(
        api_key=api_key,
        base_url=getattr(pc, "base_url", None),
        model=getattr(pc, "model", "mi-mo-v2.5"),
        is_free=getattr(pc, "is_free", True),
    )


_BUILDERS: dict[str, Any] = {
    "openai-compatible": _build_openai,
    "anthropic": _build_anthropic,
    "mimo": _build_mimo,
    "openai": _build_openai,
    "claude": _build_anthropic,
}


def _from_provider_config(pc: Any) -> BaseProvider | None:
    if not getattr(pc, "enabled", True):
        return None

    ptype = getattr(pc, "provider_type", None) or "openai-compatible"

    # fallback heuristic when provider_type is default but name suggests otherwise
    name = getattr(pc, "name", "").lower()
    if ptype == "openai-compatible":
        if "anthropic" in name or "claude" in name:
            ptype = "anthropic"
        elif "mimo" in name:
            ptype = "mimo"

    builder = _BUILDERS.get(ptype)
    if not builder:
        return None
    return builder(pc)


class ProviderFactory:
    """Auto-detect and create providers from environment or config."""

    @staticmethod
    def from_env() -> list[BaseProvider]:
        """Create providers from environment variables (fallback if config.providers empty)."""
        providers: list[BaseProvider] = []

        if os.environ.get("OPENAI_API_KEY"):
            providers.append(OpenAICompatibleProvider(
                api_key=os.environ.get("OPENAI_API_KEY"),
                model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
                provider_name="openai",
                priority=2,
                cost_per_1k_tokens=0.15,
                intelligence=0.92,
            ))

        if os.environ.get("ANTHROPIC_API_KEY"):
            providers.append(AnthropicProvider(
                api_key=os.environ.get("ANTHROPIC_API_KEY"),
                model=os.environ.get("ANTHROPIC_MODEL", "claude-3-5-sonnet-20240620"),
                priority=3,
                cost_per_1k_tokens=3.0,
                intelligence=0.96,
            ))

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

        if os.environ.get("MIMO_API_KEY") or os.environ.get("MIMO_FREE"):
            providers.append(MiMoProvider(
                api_key=os.environ.get("MIMO_API_KEY"),
                base_url=os.environ.get("MIMO_BASE_URL"),
                model=os.environ.get("MIMO_MODEL", "mi-mo-v2.5"),
                is_free=bool(os.environ.get("MIMO_FREE")),
            ))

        if not providers:
            providers.append(MiMoProvider(is_free=True))

        return providers

    @staticmethod
    def from_config(config: Any) -> list[BaseProvider]:
        """Create providers from config object."""
        providers: list[BaseProvider] = []
        provider_configs = getattr(config, "providers", []) or []

        for pc in provider_configs:
            p = _from_provider_config(pc)
            if p:
                providers.append(p)

        return providers

    @staticmethod
    def test_connection(provider: BaseProvider) -> dict[str, Any]:
        """Quick connectivity test for a provider."""
        import time
        from razor.security.secrets import mask_secret

        try:
            t0 = time.perf_counter()
            result = provider.call(
                prompt="Say 'ok' and nothing else.",
                max_tokens=10,
                temperature=0,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            content = ""
            if isinstance(result, dict):
                choices = result.get("choices") or []
                if choices and isinstance(choices, list):
                    content = choices[0].get("message", {}).get("content", "")
                else:
                    content = str(result.get("content", result))[:200]
            else:
                content = str(result)[:200]
            return {
                "ok": True,
                "latency_ms": latency_ms,
                "content_preview": content[:80],
                "provider": provider.name,
                "model": provider.model,
            }
        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
                "provider": provider.name,
                "model": provider.model,
            }
