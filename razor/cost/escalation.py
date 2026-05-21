"""Premium escalation policy for RazorCut Engine."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class EscalationDecision:
    allow_premium: bool
    reason: str
    target_budget_tokens: int


class PremiumEscalationGate:
    """Decide whether a request deserves premium spend after compression."""

    def decide(self, mode: str, complexity: float, confidence: float, compressed_tokens: int) -> EscalationDecision:
        if mode == "procedural":
            return EscalationDecision(False, "procedural_route", 0)
        if complexity >= 0.8 and confidence < 0.85:
            return EscalationDecision(True, "complex_low_confidence", max(2400, compressed_tokens))
        if complexity >= 0.65 and compressed_tokens > 1400:
            return EscalationDecision(True, "complex_context_still_large", compressed_tokens)
        return EscalationDecision(False, "compact_enough_or_confident", compressed_tokens)
