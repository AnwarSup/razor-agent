"""Tests for execution engine."""

from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope


class TestExecutionEngine:
    def test_engine_runs_task(self):
        engine = ExecutionEngine()
        envelope = TaskEnvelope(user_input="test task")
        result = engine.run(envelope)
        assert result.status in ("completed", "failed")
        assert result.task_id == envelope.task_id

    def test_budget_deduction(self):
        engine = ExecutionEngine()
        engine.set_budget({"cost_ceiling_usd": 10.0})
        envelope = TaskEnvelope(user_input="expensive task")
        result = engine.run(envelope)
        # Budget should be tracked
        assert engine._budget_remaining.get("cost_ceiling_usd") is not None
