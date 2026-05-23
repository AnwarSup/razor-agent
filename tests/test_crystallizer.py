"""Tests for SkillCrystallizer — candidate creation, promotion, status lifecycle."""

from __future__ import annotations

import pytest

from razor.memory.crystallizer import SkillCrystallizer
from razor.memory.procedural import SkillRegistry


@pytest.fixture
def registry(tmp_path):
    return SkillRegistry(db_path=str(tmp_path / "skills.db"))


@pytest.fixture
def crystallizer(registry):
    return SkillCrystallizer(registry, promotion_threshold=3, stability_threshold=0.85)


def _trace(user_input="deploy app to staging", trace_id="t1", summary="Deployed successfully", tokens=200):
    return {
        "trace_id": trace_id,
        "user_input": user_input,
        "plan_mode": "hybrid",
        "result": {
            "summary": summary,
            "saved_tokens_estimate": tokens,
            "saved_cost_estimate_usd": 0.05,
            "tool_calls": [{"tool": "terminal", "args": {"command": "deploy"}}],
        },
    }


# --- Candidate creation ---


def test_first_evaluate_creates_candidate(crystallizer, registry):
    result = crystallizer.evaluate(_trace())
    assert result["action"] == "created"
    assert result["status"] == "candidate"
    skill = registry.get(result["skill_id"])
    assert skill is not None
    assert skill["success_count"] == 1
    assert skill["stability_score"] == 0.45
    assert skill["status"] == "candidate"


def test_candidate_has_steps_from_tool_calls(crystallizer, registry):
    result = crystallizer.evaluate(_trace())
    skill = registry.get(result["skill_id"])
    assert len(skill["steps"]) == 1
    assert skill["steps"][0]["tool"] == "terminal"


def test_candidate_without_tool_calls_gets_answer_template(crystallizer, registry):
    trace = _trace()
    trace["result"]["tool_calls"] = []
    result = crystallizer.evaluate(trace)
    skill = registry.get(result["skill_id"])
    assert len(skill["steps"]) == 1
    assert skill["steps"][0]["type"] == "answer_template"


# --- Promotion lifecycle ---


def test_second_evaluate_updates_existing(crystallizer, registry):
    first = crystallizer.evaluate(_trace(trace_id="t1"))
    second = crystallizer.evaluate(_trace(trace_id="t2"))
    assert second["action"] == "updated"
    skill = registry.get(first["skill_id"])
    assert skill["success_count"] == 2


def test_promotion_threshold_reached(crystallizer, registry):
    """4 successes with threshold=3 and stability incrementing by 0.15 → active."""
    # stability progression: 0.45 → 0.60 → 0.75 → 0.90 (reaches 0.85 threshold on 4th)
    first = crystallizer.evaluate(_trace(trace_id="t1"))
    crystallizer.evaluate(_trace(trace_id="t2"))
    crystallizer.evaluate(_trace(trace_id="t3"))
    crystallizer.evaluate(_trace(trace_id="t4"))
    skill = registry.get(first["skill_id"])
    assert skill["status"] == "active"
    assert skill["success_count"] == 4


def test_promotion_below_threshold_stays_stable(crystallizer, registry):
    """2 successes with threshold=3 → status should be 'stable' (not active)."""
    crystallizer.stability_threshold = 0.6  # lower so 2 runs can reach stable
    first = crystallizer.evaluate(_trace(trace_id="t1"))
    crystallizer.evaluate(_trace(trace_id="t2"))
    skill = registry.get(first["skill_id"])
    assert skill["status"] == "stable"


def test_stability_score_increases_with_success(crystallizer, registry):
    first = crystallizer.evaluate(_trace(trace_id="t1"))
    skill1 = registry.get(first["skill_id"])
    crystallizer.evaluate(_trace(trace_id="t2"))
    skill2 = registry.get(first["skill_id"])
    assert skill2["stability_score"] > skill1["stability_score"]


# --- Token/cost accumulation ---


def test_saved_tokens_accumulate(crystallizer, registry):
    first = crystallizer.evaluate(_trace(trace_id="t1", tokens=100))
    crystallizer.evaluate(_trace(trace_id="t2", tokens=200))
    crystallizer.evaluate(_trace(trace_id="t3", tokens=300))
    skill = registry.get(first["skill_id"])
    assert skill["total_saved_tokens"] == 600


# --- Signature matching ---


def test_same_input_different_trace_ids_match_same_skill(crystallizer, registry):
    first = crystallizer.evaluate(_trace(user_input="deploy app", trace_id="t1"))
    second = crystallizer.evaluate(_trace(user_input="deploy app", trace_id="t2"))
    assert first["skill_id"] == second["skill_id"]


def test_different_inputs_create_different_skills(crystallizer, registry):
    first = crystallizer.evaluate(_trace(user_input="deploy app", trace_id="t1"))
    second = crystallizer.evaluate(_trace(user_input="summarize logs", trace_id="t2"))
    assert first["skill_id"] != second["skill_id"]


# --- Edge cases ---


def test_empty_trace_does_not_crash(crystallizer):
    result = crystallizer.evaluate({})
    assert result["action"] == "created"


def test_none_result_field(crystallizer):
    trace = {"trace_id": "t1", "user_input": "test", "plan_mode": "agentic", "result": None}
    result = crystallizer.evaluate(trace)
    assert result["action"] == "created"


# --- Status transitions via _promote_status ---


def test_promote_status_active(crystallizer):
    assert crystallizer._promote_status(count=5, stability=0.9) == "active"


def test_promote_status_stable(crystallizer):
    assert crystallizer._promote_status(count=2, stability=0.7) == "stable"


def test_promote_status_candidate_low_stability(crystallizer):
    assert crystallizer._promote_status(count=2, stability=0.3) == "candidate"
