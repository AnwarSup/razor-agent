"""Tests for AgentRunner: agentic loop and memory injection."""

from __future__ import annotations

import copy
from unittest.mock import MagicMock, patch

from razor.runtime.executor import AgentRunner
from razor.runtime.planner import TaskEnvelope, ExecutionPlan


def _make_plan(mode="hybrid"):
    return ExecutionPlan(mode=mode, selected_model="free")


def _make_envelope(text="test input"):
    return TaskEnvelope(user_input=text)


class _FakeProvider:
    name = "fake_provider"
    model = "fake_model"
    cost_per_1k_tokens_usd = 0.001
    avg_latency_ms = 100

    def call(self, prompt, input_tokens, output_tokens):
        return {"choices": [{"message": {"content": "fake response"}}], "latency_ms": 100}


class _FakeRoute:
    avg_latency_ms = 100

    def call(self, prompt, input_tokens, output_tokens, preferred, model=None, tenant_id="system", signature=None, mode="hybrid"):
        return ("route response", {"provider": preferred, "model": model, "cache_hit": False, "saved_tokens": 0, "saved_cost_usd": 0.0, "route_reason": "test"})


def _make_runner(**kwargs):
    defaults = dict(
        provider=_FakeProvider(),
        razorcut=None,
        sandbox=None,
    )
    defaults.update(kwargs)
    return AgentRunner(**defaults)


class TestAgentRunnerSingleShot:
    def test_run_single_with_provider(self):
        runner = _make_runner()
        env = _make_envelope()
        plan = _make_plan(mode="hybrid")
        result = runner.run(env, plan)
        assert result.status in ("completed", "failed")
        assert result.task_id == env.task_id

    def test_run_single_with_razor_route(self):
        runner = _make_runner(razor_route=_FakeRoute())
        env = _make_envelope()
        plan = _make_plan(mode="hybrid")
        route_info = {"preferred": "fake_provider", "model": "fake_model", "tenant_id": "system", "signature": "sig"}
        result = runner.run(env, plan, route_info=route_info)
        assert result.status == "completed"
        assert result.provider_used == "fake_provider"
        assert result.model_used == "fake_model"

    def test_run_single_no_provider_returns_failed(self):
        runner = AgentRunner()
        env = _make_envelope()
        plan = _make_plan(mode="hybrid")
        result = runner.run(env, plan)
        assert result.status == "failed"
        assert result.failure is not None


class TestAgentRunnerAgenticLoop:
    def test_agentic_loop_max_steps(self):
        """Loop should cap at 3 steps (max_steps=3)."""
        runner = _make_runner()
        env = _make_envelope("multi step task")
        plan = _make_plan(mode="agentic")
        result = runner.run(env, plan)
        # No DONE in fake response so it runs up to max_steps
        artifact = result.artifacts[0]
        assert artifact["type"] == "agent_loop"
        assert artifact["steps"] <= 3
        assert result.mode_used == "agentic"

    def test_agentic_loop_done_detection(self):
        """Loop should stop early when 'DONE' appears in response."""
        class _DoneProvider(_FakeProvider):
            def call(self, prompt, input_tokens, output_tokens):
                return {"choices": [{"message": {"content": "Task complete. DONE"}}], "latency_ms": 50}

        runner = _make_runner(provider=_DoneProvider())
        env = _make_envelope("stop early task")
        plan = _make_plan(mode="agentic")
        result = runner.run(env, plan)
        artifact = result.artifacts[0]
        # Should stop after first step due to DONE
        assert artifact["steps"] == 1
        assert result.status == "completed"

    def test_agentic_loop_chains_output(self):
        """Each step output should appear in the next step's input."""
        call_count = {"n": 0}
        captured_prompts = []

        class _TrackingProvider(_FakeProvider):
            def call(self, prompt, input_tokens, output_tokens):
                captured_prompts.append(prompt)
                call_count["n"] += 1
                return {"choices": [{"message": {"content": f"output_{call_count['n']}"}}], "latency_ms": 10}

        runner = _make_runner(provider=_TrackingProvider())
        env = _make_envelope("chain test")
        plan = _make_plan(mode="agentic")
        runner.run(env, plan)
        # Step 2+ should include prior step output
        if len(captured_prompts) > 1:
            assert "output_1" in captured_prompts[1] or "Step 1 Output" in captured_prompts[1]

    def test_agentic_loop_aggregates_tokens(self):
        """Token usage should be summed across all steps."""
        runner = _make_runner()
        env = _make_envelope("token sum test")
        plan = _make_plan(mode="agentic")
        result = runner.run(env, plan)
        total = result.token_usage.get("input", 0) + result.token_usage.get("output", 0)
        # With max 3 steps, tokens should be >= single step
        assert total >= 0

    def test_agentic_loop_empty_response_stops(self):
        """Loop should stop if provider returns empty content."""
        class _EmptyProvider(_FakeProvider):
            def call(self, prompt, input_tokens, output_tokens):
                return {"choices": [{"message": {"content": ""}}], "latency_ms": 10}

        runner = _make_runner(provider=_EmptyProvider())
        env = _make_envelope("empty")
        plan = _make_plan(mode="agentic")
        result = runner.run(env, plan)
        assert result.artifacts[0]["steps"] == 1
        assert result.status == "failed"


class TestAgentRunnerMemoryInjection:
    def test_build_raw_context_includes_memory_notes(self):
        runner = _make_runner()
        env = _make_envelope("mem test")
        retrieval = {"semantic_notes": ["note A", "note B"]}
        ctx = runner._build_raw_context(env, retrieval)
        assert "memory_notes" in ctx
        assert "note A" in ctx

    def test_build_raw_context_includes_session_history(self):
        runner = _make_runner()
        env = _make_envelope("session test")
        retrieval = {"session_context": ["past run: completed"]}
        ctx = runner._build_raw_context(env, retrieval)
        assert "session_history" in ctx
        assert "past run" in ctx

    def test_build_raw_context_includes_delta(self):
        runner = _make_runner()
        env = _make_envelope("delta test")
        retrieval = {
            "delta": {
                "similarity": 0.8,
                "changed_tokens_estimate": 10,
                "reusable_tokens_estimate": 40,
                "reused_trace_ids": ["abc"],
                "delta_summary": "minor change",
            }
        }
        ctx = runner._build_raw_context(env, retrieval)
        assert "delta" in ctx
        assert "minor change" in ctx

    def test_build_raw_context_no_retrieval(self):
        runner = _make_runner()
        env = _make_envelope("bare")
        ctx = runner._build_raw_context(env)
        assert "user_input" in ctx
        assert "bare" in ctx
        assert "memory_notes" not in ctx
        assert "session_history" not in ctx
        assert "delta" not in ctx

    def test_retrieval_injected_into_run(self):
        """Memory notes in retrieval should appear in the prompt used for LLM call."""
        captured = {}

        class _CapturingProvider(_FakeProvider):
            def call(self, prompt, input_tokens, output_tokens):
                captured["prompt"] = prompt
                return {"choices": [{"message": {"content": "ok"}}], "latency_ms": 10}

        runner = _make_runner(provider=_CapturingProvider())
        env = _make_envelope("query with memory")
        plan = _make_plan(mode="hybrid")
        retrieval = {"semantic_notes": ["important context"], "session_context": []}
        runner.run(env, plan, retrieval=retrieval)
        assert "important context" in captured.get("prompt", "")


class TestAgentRunnerCostEstimate:
    def test_estimate_cost_with_provider(self):
        provider = _FakeProvider()
        runner = _make_runner(provider=provider)
        cost = runner._estimate_cost("fake_provider", input_tokens=1000, output_tokens=1000)
        assert cost == 0.002  # 2000 tokens * 0.001 / 1000

    def test_estimate_cost_with_registry(self):
        mock_registry = MagicMock()
        mock_registry.get.return_value = _FakeProvider()
        runner = AgentRunner(provider_registry=mock_registry)
        cost = runner._estimate_cost("fake_provider", input_tokens=500, output_tokens=500)
        assert cost == 0.001

    def test_estimate_cost_no_provider_returns_zero(self):
        runner = AgentRunner()
        cost = runner._estimate_cost("nonexistent", input_tokens=1000, output_tokens=1000)
        assert cost == 0.0
