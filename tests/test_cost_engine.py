"""Tests for razor.cost.engine — RazorCutEngine integration."""

from __future__ import annotations

import pytest
from razor.cost.engine import RazorCutEngine, RazorCutResult


class DummyProvider:
    cost_per_1k_tokens_usd = 0.02


class FreeProvider:
    cost_per_1k_tokens_usd = 0.0


class TestRazorCutEngine:
    """RazorCut orchestration: budget → cache → compression → escalation → savings."""

    def setup_method(self):
        self.engine = RazorCutEngine()

    def test_prepare_returns_structured_result(self):
        result = self.engine.prepare(
            task="Summarize the error",
            raw_context="Traceback: file app.py line 10 error failed timeout",
            mode="agentic",
            provider=DummyProvider(),
        )
        assert isinstance(result, RazorCutResult)
        assert result.prompt.startswith("[RAZORCUT_INSTRUCTIONS]")
        assert result.compression.raw_tokens >= result.compression.compressed_tokens
        assert result.budget.max_input_tokens == 1600
        assert result.escalation.allow_premium is False
        assert result.cache_key is not None
        assert result.cache_hit is False

    def test_prompt_contains_task_context_budget_and_escalation(self):
        result = self.engine.prepare(
            task="Fix bug",
            raw_context="file main.py line 1 error",
            mode="agentic",
            provider=DummyProvider(),
        )
        prompt = result.prompt
        assert "[TASK]\nFix bug" in prompt
        assert "[COMPRESSED_CONTEXT]" in prompt
        assert "Input budget: 1600" in prompt
        assert "Premium escalation:" in prompt

    def test_provider_cost_used_in_savings(self):
        result = self.engine.prepare(
            task="Cost test",
            raw_context="hello " * 100,
            mode="agentic",
            provider=DummyProvider(),
        )
        assert result.savings.raw_cost_usd >= 0
        assert result.savings.compressed_cost_usd >= 0
        assert result.savings.raw_cost_usd == pytest.approx(
            result.savings.raw_tokens / 1000 * 0.02
        )

    def test_missing_provider_defaults_to_zero_cost(self):
        result = self.engine.prepare(
            task="Free test",
            raw_context="hello world",
            mode="agentic",
            provider=None,
        )
        assert result.savings.raw_cost_usd == 0.0
        assert result.savings.compressed_cost_usd == 0.0
        assert result.savings.saved_cost_usd == 0.0

    def test_procedural_mode_zero_budget_but_safe_compression(self):
        result = self.engine.prepare(
            task="Do procedural",
            raw_context="context still exists",
            mode="procedural",
            provider=DummyProvider(),
        )
        assert result.budget.max_input_tokens == 0
        assert result.budget.max_output_tokens == 0
        assert result.escalation.allow_premium is False
        assert result.escalation.reason == "procedural_route"
        # Engine guards max_tokens with `budget.max_input_tokens or 1`.
        assert result.compression.compressed_tokens <= 1

    def test_high_complexity_budget_and_escalation(self):
        long_context = "important error line budget cost timeout\n" * 600
        result = self.engine.prepare(
            task="Complex architecture audit",
            raw_context=long_context,
            mode="agentic",
            provider=DummyProvider(),
            task_profile={"complexity": 0.9},
            confidence=0.5,
        )
        assert result.budget.reason == "premium_sniper_budget"
        assert result.budget.max_input_tokens == 2400
        assert result.escalation.allow_premium is True
        assert result.escalation.reason == "complex_low_confidence"

    def test_hybrid_budget(self):
        result = self.engine.prepare(
            task="Hybrid task",
            raw_context="some context",
            mode="hybrid",
            provider=DummyProvider(),
        )
        assert result.budget.max_input_tokens == 900
        assert result.budget.max_output_tokens == 160
        assert result.budget.reason == "hybrid_compact_budget"

    def test_cache_hit_on_second_identical_prepare(self):
        task = "Repeat task"
        context = "same context repeated enough to cache"
        first = self.engine.prepare(task=task, raw_context=context, mode="agentic", provider=DummyProvider())
        second = self.engine.prepare(task=task, raw_context=context, mode="agentic", provider=DummyProvider())
        assert first.cache_hit is False
        assert second.cache_hit is True
        assert first.cache_key == second.cache_key
        assert "RAZORCUT_CACHE_HIT" in second.compression.original_text or "RAZORCUT_CACHE_HIT" in second.prompt

    def test_cache_hit_adds_tokens_saved_to_raw_savings(self):
        task = "Repeat for savings"
        context = "long context " * 200
        first = self.engine.prepare(task=task, raw_context=context, mode="agentic", provider=DummyProvider())
        second = self.engine.prepare(task=task, raw_context=context, mode="agentic", provider=DummyProvider())
        assert second.cache_hit is True
        # Cache hit path counts cached-context tokens saved into raw_tokens.
        assert second.savings.raw_tokens >= second.savings.compressed_tokens

    def test_cache_key_created_even_after_hit(self):
        task = "cache key task"
        context = "context"
        self.engine.prepare(task, context, "agentic", provider=DummyProvider())
        result = self.engine.prepare(task, context, "agentic", provider=DummyProvider())
        assert result.cache_key is not None
        assert len(result.cache_key) == 24
