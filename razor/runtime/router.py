"""Provider and model routing with budget awareness."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from razor.runtime.planner import ExecutionPlan, TaskEnvelope

@dataclass
class RouteDecision:
    provider: str
    model: str | None
    reason: str
    estimated_cost: float = 0.0
    is_fallback: bool = False


class SmartRouter:
    """Routes tasks to the cheapest suitable provider."""

    def __init__(self, provider_registry, config=None, bench=None):
        self.registry = provider_registry
        self.config = config
        self.bench = bench

    def route(
        self,
        plan: "ExecutionPlan",
        envelope: "TaskEnvelope",
        budget_remaining: dict | None = None,
    ) -> RouteDecision:
        """Select best provider for the execution plan."""
        budget_remaining = budget_remaining or {}

        if plan.mode == "procedural":
            return RouteDecision(
                provider="procedural",
                model=None,
                reason="Direct skill execution, no LLM needed",
                estimated_cost=0.0,
            )

        desired = plan.selected_model or "free"
        if desired == "free":
            free = self.registry.select(kind="llm", budget={"prefer_free": True})
            if free:
                return RouteDecision(
                    provider=free.name,
                    model=getattr(free, "model", None),
                    reason="Free provider selected by plan",
                    estimated_cost=plan.estimated_cost_usd,
                )
            return RouteDecision(
                provider="none",
                model=None,
                reason="No free provider available",
                estimated_cost=0.0,
                is_fallback=True,
            )

        if desired == "premium":
            premium_candidates = [
                p for p in self.registry.list(kind="llm")
                if p.is_available() and not p.is_free
            ]
            if premium_candidates:
                premium = self._bench_preferred(premium_candidates, envelope.user_input) or premium_candidates[0]
                return RouteDecision(
                    provider=premium.name,
                    model=getattr(premium, "model", None),
                    reason="Premium provider selected by plan",
                    estimated_cost=plan.estimated_cost_usd,
                )
            free = self.registry.select(kind="llm", budget={"prefer_free": True})
            if free:
                return RouteDecision(
                    provider=free.name,
                    model=getattr(free, "model", None),
                    reason="Premium unavailable, falling back to free provider",
                    estimated_cost=0.0,
                    is_fallback=True,
                )
            return RouteDecision(
                provider="none",
                model=None,
                reason="No suitable provider available for premium route",
                estimated_cost=0.0,
                is_fallback=True,
            )

        if desired == "none":
            return RouteDecision(
                provider="procedural",
                model=None,
                reason="No provider required",
                estimated_cost=0.0,
            )

        fallback = self.registry.select(kind="llm")
        if fallback:
            return RouteDecision(
                provider=fallback.name,
                model=getattr(fallback, "model", None),
                reason="Fallback provider for execution",
                estimated_cost=plan.estimated_cost_usd,
                is_fallback=True,
            )

        return RouteDecision(
            provider="none",
            model=None,
            reason="No suitable provider available",
            estimated_cost=0.0,
            is_fallback=True,
        )

    def _bench_preferred(self, candidates: list, user_input: str):
        if not self.bench:
            return None
        ranked = self.bench.rank(task_type=self.bench.task_type(user_input), limit=20)
        names = [r["provider"] for r in ranked]
        for name in names:
            for candidate in candidates:
                if candidate.name == name:
                    return candidate
        return None
