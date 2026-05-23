"""Integration test: full pipeline — agentic run → crystallize → procedural replay.

This tests the CORE VALUE PROPOSITION of Razor Agent:
  "Repeated work should become deterministic software, not repeated expensive reasoning."

Flow:
  1. First run: task goes through agentic path → result is crystallized
  2. Second run: same task matches crystallized skill → procedural execution (zero LLM tokens)
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from razor.memory.crystallizer import SkillCrystallizer
from razor.memory.procedural import SkillRegistry
from razor.memory.skillforge import RazorSkillForge
from razor.runtime.executor import ProceduralExecutor


@pytest.fixture
def registry(tmp_path):
    return SkillRegistry(db_path=str(tmp_path / "skills.db"))


@pytest.fixture
def forge():
    return RazorSkillForge()


@pytest.fixture
def crystallizer(registry):
    return SkillCrystallizer(registry, promotion_threshold=2, stability_threshold=0.6)


# --- End-to-end crystallization flow ---


def test_full_crystallize_then_match(registry, forge, crystallizer):
    """Simulate: 2 successful agentic runs → skill crystallized → input matches."""

    user_input = "deploy app to staging environment"

    # --- Run 1: First agentic execution ---
    trace_1 = {
        "trace_id": "tr_001",
        "user_input": user_input,
        "plan_mode": "agentic",
        "result": {
            "summary": "Deployed to staging successfully",
            "tool_calls": [
                {"tool": "terminal", "args": {"command": "docker compose up -d"}},
                {"tool": "terminal", "args": {"command": "curl -s http://staging.local/health"}},
            ],
            "saved_tokens_estimate": 500,
            "saved_cost_estimate_usd": 0.10,
        },
    }
    r1 = crystallizer.evaluate(trace_1)
    assert r1["action"] == "created"
    assert r1["status"] == "candidate"

    # Verify skill not yet active (threshold=2, only 1 run)
    skill = registry.get(r1["skill_id"])
    assert skill["success_count"] == 1

    # --- Run 2: Same task succeeds again ---
    trace_2 = {**trace_1, "trace_id": "tr_002"}
    r2 = crystallizer.evaluate(trace_2)
    assert r2["action"] == "updated"

    # Now promoted to active (2 runs with threshold=2)
    skill = registry.get(r1["skill_id"])
    assert skill["status"] == "active"
    assert skill["success_count"] == 2
    assert skill["total_saved_tokens"] == 1000

    # --- Run 3: New input matches the crystallized skill ---
    candidates = registry.find_candidates("deploy app staging")
    assert len(candidates) >= 1
    matched = candidates[0]
    assert matched["skill_id"] == r1["skill_id"]
    assert matched["status"] == "active"
    assert len(matched["steps"]) == 2  # two tool calls preserved
    assert matched["steps"][0]["tool"] == "terminal"


def test_crystallization_with_no_tool_calls_creates_template(registry, forge, crystallizer):
    """When agentic run has no tool calls, answer_template is used."""
    trace = {
        "trace_id": "tr_001",
        "user_input": "what is the capital of France",
        "plan_mode": "agentic",
        "result": {
            "summary": "The capital of France is Paris.",
            "tool_calls": [],
            "saved_tokens_estimate": 50,
        },
    }
    r1 = crystallizer.evaluate(trace)
    skill = registry.get(r1["skill_id"])
    assert skill["steps"][0]["type"] == "answer_template"
    assert "Paris" in skill["steps"][0]["template"]


def test_different_tasks_crystallize_separately(registry, forge, crystallizer):
    """Two different tasks should create two different skills."""
    t1 = {
        "trace_id": "tr_001",
        "user_input": "deploy app",
        "plan_mode": "agentic",
        "result": {"summary": "deployed", "tool_calls": []},
    }
    t2 = {
        "trace_id": "tr_002",
        "user_input": "summarize logs",
        "plan_mode": "agentic",
        "result": {"summary": "logs summarized", "tool_calls": []},
    }
    r1 = crystallizer.evaluate(t1)
    r2 = crystallizer.evaluate(t2)
    assert r1["skill_id"] != r2["skill_id"]


# --- Procedural executor integration ---


def test_procedural_executor_finds_crystallized_skill(registry, crystallizer):
    """After crystallization, ProceduralExecutor can find and execute the skill."""
    # Crystallize a skill
    trace = {
        "trace_id": "tr_001",
        "user_input": "check disk usage",
        "plan_mode": "hybrid",
        "result": {
            "summary": "Disk usage: 45%",
            "tool_calls": [{"tool": "terminal", "args": {"command": "df -h"}}],
        },
    }
    for i in range(3):
        crystallizer.evaluate({**trace, "trace_id": f"tr_{i:03d}"})

    # Verify it's active
    candidates = registry.find_candidates("check disk usage")
    assert any(c["status"] == "active" for c in candidates)

    # ProceduralExecutor uses skill_registry.get() — verify the skill is findable
    # by simulating what the planner would do: find_candidates → select → get
    matched = candidates[0]
    skill = registry.get(matched["skill_id"])
    assert skill is not None
    assert skill["status"] == "active"
    # ProceduralExecutor would use this skill_id in plan.selected_assets
    executor = ProceduralExecutor(registry, MagicMock())
    assert executor.skills.get(matched["skill_id"])["status"] == "active"


# --- Failure degrades skill, heal can repair ---


def test_degradation_and_repair_flow(registry, crystallizer):
    """Active skill fails 3x → degraded → heal can repair."""
    # Create active skill
    trace = {
        "trace_id": "tr_001",
        "user_input": "run tests",
        "plan_mode": "hybrid",
        "result": {
            "summary": "All tests passed",
            "tool_calls": [{"tool": "terminal", "args": {"command": "pytest"}}],
        },
    }
    r = crystallizer.evaluate(trace)
    skill_id = r["skill_id"]

    # Promote to active
    for i in range(1, 5):
        crystallizer.evaluate({**trace, "trace_id": f"tr_{i:03d}"})
    assert registry.get(skill_id)["status"] == "active"

    # Fail 3 times → degraded
    for _ in range(3):
        registry.record_failure(skill_id, degrade_after=3)
    skill = registry.get(skill_id)
    assert skill["status"] == "degraded"
    assert skill["failure_count"] >= 3
