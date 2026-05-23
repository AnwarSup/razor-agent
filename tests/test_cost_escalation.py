"""Tests for razor.cost.escalation — PremiumEscalationGate."""

from __future__ import annotations

import pytest
from razor.cost.escalation import EscalationDecision, PremiumEscalationGate


class TestEscalationDecision:
    def test_fields(self):
        d = EscalationDecision(allow_premium=True, reason="test", target_budget_tokens=2400)
        assert d.allow_premium is True
        assert d.reason == "test"
        assert d.target_budget_tokens == 2400


class TestPremiumEscalationGate:
    def setup_method(self):
        self.gate = PremiumEscalationGate()

    def test_procedural_always_blocked(self):
        d = self.gate.decide("procedural", complexity=0.99, confidence=0.0, compressed_tokens=5000)
        assert d.allow_premium is False
        assert d.reason == "procedural_route"
        assert d.target_budget_tokens == 0

    def test_complex_low_confidence_escalates(self):
        d = self.gate.decide("agentic", complexity=0.85, confidence=0.5, compressed_tokens=1000)
        assert d.allow_premium is True
        assert d.reason == "complex_low_confidence"
        assert d.target_budget_tokens == 2400  # max(2400, 1000)

    def test_complex_low_confidence_with_large_context(self):
        d = self.gate.decide("agentic", complexity=0.9, confidence=0.7, compressed_tokens=3000)
        assert d.allow_premium is True
        assert d.reason == "complex_low_confidence"
        assert d.target_budget_tokens == 3000  # max(2400, 3000)

    def test_complex_threshold_exactly_08(self):
        d = self.gate.decide("agentic", complexity=0.8, confidence=0.84, compressed_tokens=500)
        assert d.allow_premium is True
        assert d.reason == "complex_low_confidence"

    def test_complex_threshold_below_08_high_confidence(self):
        d = self.gate.decide("agentic", complexity=0.8, confidence=0.85, compressed_tokens=500)
        # Falls through to next rule: complexity >= 0.65 and tokens > 1400? No.
        assert d.allow_premium is False
        assert d.reason == "compact_enough_or_confident"

    def test_medium_complexity_large_context_escalates(self):
        d = self.gate.decide("agentic", complexity=0.7, confidence=0.9, compressed_tokens=1500)
        assert d.allow_premium is True
        assert d.reason == "complex_context_still_large"
        assert d.target_budget_tokens == 1500

    def test_medium_complexity_small_context_compact(self):
        d = self.gate.decide("agentic", complexity=0.7, confidence=0.9, compressed_tokens=1400)
        assert d.allow_premium is False
        assert d.reason == "compact_enough_or_confident"

    def test_low_complexity_compact(self):
        d = self.gate.decide("agentic", complexity=0.3, confidence=0.9, compressed_tokens=200)
        assert d.allow_premium is False
        assert d.reason == "compact_enough_or_confident"

    def test_hybrid_mode_not_procedural(self):
        d = self.gate.decide("hybrid", complexity=0.5, confidence=0.5, compressed_tokens=500)
        assert d.allow_premium is False  # hybrid is not procedural
        assert d.reason == "compact_enough_or_confident"
