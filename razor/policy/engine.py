"""Policy engine for governance and safety."""

from __future__ import annotations

from dataclasses import dataclass, field

from razor.policy.razorguard import RazorGuard


@dataclass
class PolicyDecision:
    status: str  # allow | deny | require_review
    reasons: list[str] = field(default_factory=list)
    applied_rules: list[str] = field(default_factory=list)
    approved_scopes: dict[str, list[str]] = field(default_factory=lambda: {"tools": [], "secrets": [], "targets": []})


class PolicyEngine:
    """Evaluates tasks against governance policies."""

    def __init__(self, config=None):
        self.config = config
        self.guard = RazorGuard()

    def evaluate(self, envelope, plan) -> PolicyDecision:
        """Evaluate if execution should proceed."""
        guard = self.guard.evaluate(envelope, plan)
        scopes = {"tools": [], "secrets": [], "targets": []}
        return PolicyDecision(
            status=guard.status,
            reasons=guard.reasons,
            applied_rules=guard.rules,
            approved_scopes=scopes,
        )
