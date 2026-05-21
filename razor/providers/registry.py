"""Provider registry with priority-based selection."""

from typing import Optional

from .base import BaseProvider


class ProviderRegistry:
    """Registry for pluggable providers."""

    def __init__(self):
        self._providers: list[BaseProvider] = []

    def register(self, provider: BaseProvider) -> None:
        self._providers.append(provider)

    def get(self, name: str) -> Optional[BaseProvider]:
        for p in self._providers:
            if p.name == name:
                return p
        return None

    def list(self) -> list[str]:
        return [p.name for p in self._providers]

    def select(
        self,
        kind: str = "llm",
        budget: dict | None = None,
        task_profile: dict | None = None,
    ) -> Optional[BaseProvider]:
        candidates = [p for p in self._providers if p.kind == kind and p.is_available()]
        if not candidates:
            return None

        budget = budget or {}
        task_profile = task_profile or {}
        prefer_free = budget.get("prefer_free", False)
        min_intelligence = float(task_profile.get("min_intelligence", 0.0))
        require_tools = bool(task_profile.get("require_tools", False))
        exclude = set(task_profile.get("exclude", []))

        if exclude:
            candidates = [c for c in candidates if c.name not in exclude]
            if not candidates:
                return None

        if require_tools:
            candidates = [c for c in candidates if c.supports_tools]
            if not candidates:
                return None

        capable = [c for c in candidates if c.intelligence_score >= min_intelligence]
        if capable:
            candidates = capable

        if prefer_free:
            free_candidates = [c for c in candidates if c.is_free]
            if free_candidates:
                free_candidates.sort(key=lambda p: (-p.intelligence_score, p.avg_latency_ms, -p.priority))
                return free_candidates[0]

        # Cost-first, intelligence-second, latency-third, priority-fourth
        candidates.sort(
            key=lambda p: (p.cost_per_1k_tokens_usd, -p.intelligence_score, p.avg_latency_ms, -getattr(p, "priority", 0))
        )
        return candidates[0]

    def select_for_attempt(
        self,
        kind: str = "llm",
        min_intelligence: float = 0.0,
        require_tools: bool = False,
        prefer_free: bool = False,
        exclude: set[str] | None = None,
    ) -> Optional[BaseProvider]:
        providers = [p for p in self._providers if p.kind == kind and p.is_available()]
        if exclude:
            providers = [p for p in providers if p.name not in exclude]
        if not providers:
            return None
        return self.select(
            kind=kind,
            budget={"prefer_free": prefer_free},
            task_profile={
                "min_intelligence": min_intelligence,
                "require_tools": require_tools,
                "exclude": list(exclude or []),
            },
        )

    def list(self, kind: str | None = None) -> list:
        providers = self._providers
        if kind:
            providers = [p for p in providers if p.kind == kind]
        return providers

    def list_names(self) -> list:
        return [p.name for p in self._providers]
