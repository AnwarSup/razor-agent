"""Tests for execution planner."""

import pytest

from razor.runtime.planner import ExecutionPlanner, TaskEnvelope


class TestExecutionPlanner:
    def test_procedural_route_when_skill_confident(self):
        planner = ExecutionPlanner()
        envelope = TaskEnvelope(user_input="deploy app")
        context = {
            "procedural_candidates": [{"id": "deploy_skill", "stability_score": 0.95}],
        }
        plan = planner.plan(envelope, context)
        assert plan.mode == "procedural"
        assert plan.selected_model == "none"

    def test_hybrid_route_when_skill_moderate(self):
        planner = ExecutionPlanner()
        envelope = TaskEnvelope(user_input="analyze logs")
        context = {
            "procedural_candidates": [{"id": "analyze_skill", "stability_score": 0.75}],
        }
        plan = planner.plan(envelope, context)
        assert plan.mode == "hybrid"

    def test_agentic_route_for_novel_complex_task(self):
        planner = ExecutionPlanner()
        envelope = TaskEnvelope(user_input="design a new distributed system with consensus algorithm")
        context = {}
        plan = planner.plan(envelope, context)
        assert plan.mode == "agentic"
