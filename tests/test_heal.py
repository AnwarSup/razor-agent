"""Tests for RazorHeal — self-repair of degraded procedural skills."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from razor.memory.heal import RazorHeal
from razor.memory.procedural import SkillRegistry
from razor.runtime.executor import ExecutionResult


@pytest.fixture
def registry(tmp_path):
    return SkillRegistry(db_path=str(tmp_path / "skills.db"))


def _mock_engine(registry):
    engine = MagicMock()
    engine.skill_registry = registry
    engine.episodic = MagicMock()
    return engine


def _register_degraded_skill(registry, skill_id="skill_test", heal_attempts=0):
    registry.register(skill_id, {
        "title": "test skill",
        "description": "a test skill",
        "signature": "test skill",
        "status": "degraded",
        "failure_count": 3,
        "success_count": 5,
        "heal_attempt_count": heal_attempts,
        "steps": [{"type": "tool_call", "tool": "terminal", "args": {"command": "echo test"}}],
    })


def _successful_result(summary):
    return ExecutionResult(
        task_id="t1",
        trace_id="tr1",
        status="completed",
        summary=summary,
        mode_used="agentic",
        provider_used="openai",
    )


# --- Skip conditions ---


def test_skip_when_skill_not_found(registry):
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)
    result = heal.check_and_repair("nonexistent")
    assert result["action"] == "skip"
    assert "not found" in result["reason"]


def test_skip_when_not_degraded(registry):
    registry.register("s1", {"title": "ok", "status": "active", "steps": []})
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)
    result = heal.check_and_repair("s1")
    assert result["action"] == "skip"
    assert "not degraded" in result["reason"]


def test_skip_when_max_heal_attempts_reached(registry):
    _register_degraded_skill(registry, heal_attempts=3)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)
    result = heal.check_and_repair("skill_test")
    assert result["action"] == "skip"
    assert "max heal attempts" in result["reason"]
    # Should mark as failed
    skill = registry.get("skill_test")
    assert skill["status"] == "failed"


# --- Successful repair ---


def test_successful_repair(registry):
    _register_degraded_skill(registry)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)

    fixed_json = json.dumps({
        "skill_id": "skill_test",
        "title": "fixed test skill",
        "description": "repaired",
        "steps": [{"tool": "terminal", "args": {"command": "echo fixed"}}],
        "status": "active",
        "reasoning": "fixed the command",
    })
    engine.run.return_value = _successful_result(fixed_json)

    result = heal.check_and_repair("skill_test")
    assert result["action"] == "repaired"
    assert result["reason"] == "fixed the command"

    skill = registry.get("skill_test")
    assert skill["status"] == "active"
    assert skill["failure_count"] == 0
    assert skill["heal_attempt_count"] == 1


def test_heal_attempt_incremented_on_success(registry):
    _register_degraded_skill(registry, heal_attempts=0)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)

    fixed_json = json.dumps({
        "steps": [{"tool": "terminal", "args": {"command": "fixed"}}],
        "reasoning": "fixed",
    })
    engine.run.return_value = _successful_result(fixed_json)

    heal.check_and_repair("skill_test")
    skill = registry.get("skill_test")
    assert skill["heal_attempt_count"] == 1


# --- Repair failure: agent returns garbage ---


def test_repair_fails_on_empty_result(registry):
    _register_degraded_skill(registry)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)

    engine.run.return_value = ExecutionResult(
        task_id="t1", trace_id="tr1", status="completed", summary="",
        mode_used="agentic", provider_used="openai",
    )

    result = heal.check_and_repair("skill_test")
    assert result["action"] == "repair_failed"
    skill = registry.get("skill_test")
    assert skill["status"] == "failed"


def test_repair_fails_on_invalid_json(registry):
    _register_degraded_skill(registry)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)

    engine.run.return_value = _successful_result("this is not json at all")

    result = heal.check_and_repair("skill_test")
    assert result["action"] == "repair_failed"


def test_repair_fails_on_missing_steps(registry):
    _register_degraded_skill(registry)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)

    engine.run.return_value = _successful_result(json.dumps({"title": "no steps field"}))

    result = heal.check_and_repair("skill_test")
    assert result["action"] == "repair_failed"


# --- Validation: identical steps rejected ---


def test_repair_fails_when_steps_identical(registry):
    _register_degraded_skill(registry)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)

    # Return EXACTLY the same steps as registered (must match type field)
    same_steps = [{"type": "tool_call", "tool": "terminal", "args": {"command": "echo test"}}]
    engine.run.return_value = _successful_result(json.dumps({
        "steps": same_steps,
        "reasoning": "nothing changed",
    }))

    result = heal.check_and_repair("skill_test")
    assert result["action"] == "validation_failed"
    assert "identical" in result["reason"]


# --- JSON extraction ---


def test_extract_json_from_markdown_block(heal_instance=None):
    heal = RazorHeal(MagicMock())
    text = '```json\n{"steps": [{"tool": "x"}]}\n```'
    result = heal._extract_json(text)
    assert result == {"steps": [{"tool": "x"}]}


def test_extract_json_from_plain_block():
    heal = RazorHeal(MagicMock())
    text = '```\n{"steps": []}\n```'
    result = heal._extract_json(text)
    assert result == {"steps": []}


def test_extract_json_plain():
    heal = RazorHeal(MagicMock())
    text = '{"steps": [{"tool": "t"}]}'
    result = heal._extract_json(text)
    assert result["steps"][0]["tool"] == "t"


# --- Engine run failure ---


def test_repair_fails_when_engine_run_fails(registry):
    _register_degraded_skill(registry)
    engine = _mock_engine(registry)
    heal = RazorHeal(engine)

    engine.run.return_value = ExecutionResult(
        task_id="t1", trace_id="tr1", status="failed", summary=None,
        mode_used="agentic", provider_used="openai",
    )

    result = heal.check_and_repair("skill_test")
    assert result["action"] == "repair_failed"
