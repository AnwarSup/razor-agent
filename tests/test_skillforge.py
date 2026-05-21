"""Tests for RazorSkillForge procedural crystallization."""

from razor.memory.crystallizer import SkillCrystallizer
from razor.memory.procedural import SkillRegistry
from razor.memory.skillforge import RazorSkillForge


def test_skillforge_creates_stable_signature():
    forge = RazorSkillForge()
    a = forge.signature("Summarize deployment logs for API service")
    b = forge.signature("summarize deployment logs for api service please")
    assert "summarize" in a
    assert a.split()[:4] == b.split()[:4]


def test_crystallizer_promotes_repeated_successes(tmp_path):
    registry = SkillRegistry(db_path=str(tmp_path / "skills.db"))
    crystallizer = SkillCrystallizer(registry, promotion_threshold=2, stability_threshold=0.6)
    trace = {
        "trace_id": "t1",
        "user_input": "summarize deployment logs",
        "plan_mode": "hybrid",
        "result": {
            "summary": "Known summary pattern",
            "saved_tokens_estimate": 100,
            "saved_cost_estimate_usd": 0.05,
        },
    }
    first = crystallizer.evaluate(trace)
    second = crystallizer.evaluate({**trace, "trace_id": "t2"})
    skill = registry.get(first["skill_id"])
    assert second["action"] == "updated"
    assert skill["status"] == "active"
    assert skill["success_count"] == 2
    assert skill["steps"]
    assert skill["total_saved_tokens"] == 200


def test_find_candidates_includes_candidates(tmp_path):
    registry = SkillRegistry(db_path=str(tmp_path / "skills.db"))
    registry.register(
        "skill_x",
        {
            "title": "summarize deployment logs [hybrid]",
            "description": "candidate",
            "signature": "summarize deployment logs",
            "stability_score": 0.45,
            "success_count": 1,
            "status": "candidate",
        },
    )
    assert registry.find_candidates("summarize deployment logs")
