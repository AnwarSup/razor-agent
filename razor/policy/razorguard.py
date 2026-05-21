"""RazorGuard policy engine for governance and cost control."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GuardDecision:
    status: str  # allow | deny | require_review
    reasons: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)


class RazorGuard:
    """Budget, premium, and side-effect guardrails."""

    RISKY_WORDS = ["delete", "remove", "drop", "transfer", "send", "withdraw", "drain", "publish", "deploy"]

    def evaluate(self, envelope, plan) -> GuardDecision:
        reasons: list[str] = []
        rules: list[str] = []
        status = "allow"

        budget = envelope.budget or {}
        ceiling = budget.get("cost_ceiling_usd")
        if ceiling is not None and plan.estimated_cost_usd > ceiling:
            reasons.append(f"Estimated cost ${plan.estimated_cost_usd:.4f} exceeds ceiling ${ceiling:.4f}")
            rules.append("cost_ceiling")
            status = "require_review"

        max_premium = budget.get("max_premium_calls", None)
        if max_premium == 0 and plan.selected_model == "premium":
            reasons.append("Premium model blocked by max_premium_calls=0")
            rules.append("premium_blocked")
            status = "require_review"

        constraints = envelope.constraints or {}
        text = envelope.user_input.lower()
        if constraints.get("allow_side_effects") is False and any(w in text for w in self.RISKY_WORDS):
            reasons.append("Risky side-effect intent blocked by allow_side_effects=false")
            rules.append("side_effect_block")
            status = "deny"

        if constraints.get("require_review"):
            reasons.append("Explicit review required by constraint")
            rules.append("explicit_review")
            status = "require_review" if status != "deny" else status

        if not reasons:
            reasons.append("RazorGuard allow")
            rules.append("razorguard_default_allow")
        return GuardDecision(status=status, reasons=reasons, rules=rules)
