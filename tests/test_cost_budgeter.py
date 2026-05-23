"""Tests for razor.cost.budgeter — PromptBudgeter + PromptBudget."""

from __future__ import annotations

import pytest
from razor.cost.budgeter import PromptBudget, PromptBudgeter


class TestPromptBudget:
    """PromptBudget dataclass tests."""

    def test_fields(self):
        b = PromptBudget(max_input_tokens=100, max_output_tokens=50, reason="test")
        assert b.max_input_tokens == 100
        assert b.max_output_tokens == 50
        assert b.reason == "test"


class TestPromptBudgeter:
    """PromptBudgeter.budget() mode routing tests."""

    def setup_method(self):
        self.budgeter = PromptBudgeter()

    def test_procedural_mode_zero_budget(self):
        b = self.budgeter.budget("procedural")
        assert b.max_input_tokens == 0
        assert b.max_output_tokens == 0
        assert b.reason == "procedural_no_llm"

    def test_hybrid_mode_compact(self):
        b = self.budgeter.budget("hybrid")
        assert b.max_input_tokens == 900
        assert b.max_output_tokens == 160
        assert b.reason == "hybrid_compact_budget"

    def test_high_complexity_premium(self):
        b = self.budgeter.budget("agentic", task_profile={"complexity": 0.8})
        assert b.max_input_tokens == 2400
        assert b.max_output_tokens == 420
        assert b.reason == "premium_sniper_budget"

    def test_high_complexity_exact_threshold(self):
        b = self.budgeter.budget("agentic", task_profile={"complexity": 0.75})
        assert b.max_input_tokens == 2400
        assert b.reason == "premium_sniper_budget"

    def test_low_complexity_agentic_compact(self):
        b = self.budgeter.budget("agentic", task_profile={"complexity": 0.3})
        assert b.max_input_tokens == 1600
        assert b.max_output_tokens == 300
        assert b.reason == "agentic_compact_budget"

    def test_default_complexity(self):
        b = self.budgeter.budget("agentic")
        assert b.max_input_tokens == 1600
        assert b.reason == "agentic_compact_budget"

    def test_unknown_mode_defaults_to_agentic(self):
        b = self.budgeter.budget("unknown_mode")
        assert b.max_input_tokens == 1600
        assert b.reason == "agentic_compact_budget"

    def test_procedural_overrides_complexity(self):
        b = self.budgeter.budget("procedural", task_profile={"complexity": 0.99})
        assert b.max_input_tokens == 0
        assert b.reason == "procedural_no_llm"

    def test_hybrid_overrides_complexity(self):
        b = self.budgeter.budget("hybrid", task_profile={"complexity": 0.99})
        assert b.max_input_tokens == 900
        assert b.reason == "hybrid_compact_budget"
