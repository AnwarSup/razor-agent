"""Guardrails for specific risk classes."""

from typing import Any


class Guardrails:
    """Pre-built guardrails for common safety concerns."""

    @staticmethod
    def spend_guardrail(envelope: Any, plan: Any) -> tuple[bool, str]:
        """Check spend constraints."""
        ceiling = envelope.budget.get("cost_ceiling_usd")
        if ceiling is not None and plan.estimated_cost_usd > ceiling:
            return False, f"Cost ${plan.estimated_cost_usd:.2f} exceeds ceiling ${ceiling:.2f}"
        return True, ""

    @staticmethod
    def network_guardrail(envelope: Any) -> tuple[bool, str]:
        """Check network access permission."""
        if not envelope.constraints.get("allow_network", True):
            return False, "Network access denied by constraint"
        return True, ""
