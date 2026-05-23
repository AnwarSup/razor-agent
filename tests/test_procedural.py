"""Tests for SkillRegistry — register, get, find, failure, lifecycle."""

from __future__ import annotations

import pytest

from razor.memory.procedural import SkillRegistry


@pytest.fixture
def registry(tmp_path):
    return SkillRegistry(db_path=str(tmp_path / "skills.db"))


def _metadata(**overrides):
    base = {
        "title": "deploy staging",
        "description": "Deploy app to staging environment",
        "signature": "deploy staging",
        "stability_score": 0.5,
        "success_count": 1,
        "failure_count": 0,
        "status": "candidate",
        "steps": [{"type": "tool_call", "tool": "terminal", "args": {"command": "deploy"}}],
        "required_tools": ["terminal"],
    }
    base.update(overrides)
    return base


# --- Register & Get ---


def test_register_and_get(registry):
    registry.register("skill_1", _metadata())
    skill = registry.get("skill_1")
    assert skill is not None
    assert skill["title"] == "deploy staging"
    assert skill["steps"] == [{"type": "tool_call", "tool": "terminal", "args": {"command": "deploy"}}]


def test_get_nonexistent_returns_none(registry):
    assert registry.get("nonexistent") is None


def test_register_overwrites_existing(registry):
    registry.register("skill_1", _metadata(title="v1"))
    registry.register("skill_1", _metadata(title="v2"))
    skill = registry.get("skill_1")
    assert skill["title"] == "v2"


def test_json_fields_decoded(registry):
    registry.register("skill_1", _metadata(
        parameter_schema={"type": "object"},
        required_tools=["terminal", "git"],
        required_secrets=["api_key"],
        invalidation_rules={"max_failures": 3},
    ))
    skill = registry.get("skill_1")
    assert isinstance(skill["parameter_schema"], dict)
    assert isinstance(skill["required_tools"], list)
    assert isinstance(skill["required_secrets"], list)
    assert isinstance(skill["invalidation_rules"], dict)


# --- Find candidates ---


def test_find_candidates_by_title(registry):
    registry.register("s1", _metadata(title="deploy staging app"))
    registry.register("s2", _metadata(title="summarize logs", signature="summarize logs logs", description="Summarize log files"))
    results = registry.find_candidates("deploy staging")
    ids = [r["skill_id"] for r in results]
    assert "s1" in ids
    assert "s2" not in ids


def test_find_candidates_by_signature(registry):
    registry.register("s1", _metadata(signature="deploy production server"))
    results = registry.find_candidates("deploy production")
    assert len(results) >= 1


def test_find_candidates_excludes_failed_skills(registry):
    registry.register("s1", _metadata(status="failed"))
    results = registry.find_candidates("deploy staging")
    assert len(results) == 0


def test_find_candidates_include_candidates_false(registry):
    registry.register("s1", _metadata(status="candidate"))
    registry.register("s2", _metadata(status="active", title="deploy staging active"))
    results = registry.find_candidates("deploy staging", include_candidates=False)
    ids = [r["skill_id"] for r in results]
    assert "s2" in ids
    assert "s1" not in ids


def test_find_candidates_empty_input(registry):
    registry.register("s1", _metadata())
    assert registry.find_candidates("") == []
    assert registry.find_candidates("ab") == []  # too short


# --- Tenant isolation ---


def test_tenant_isolation(registry):
    registry.register("s1", _metadata(tenant_id="tenant_a"))
    registry.for_tenant("tenant_b")
    assert registry.get("s1") is None  # tenant_b can't see tenant_a


def test_global_skill_visible_to_all_tenants(registry):
    registry.register("s1", _metadata(tenant_id="system", is_global=True))
    registry.for_tenant("tenant_a")
    skill = registry.get("s1")
    assert skill is not None


# --- Failure recording ---


def test_record_failure_increments_count(registry):
    registry.register("s1", _metadata(failure_count=0))
    result = registry.record_failure("s1")
    assert result["failure_count"] == 1


def test_record_failure_degrades_after_threshold(registry):
    registry.register("s1", _metadata(failure_count=2, status="active"))
    result = registry.record_failure("s1", degrade_after=3)
    assert result["status"] == "degraded"
    assert result["failure_count"] == 3  # 2 + 1 = 3


def test_record_failure_no_degrade_below_threshold(registry):
    registry.register("s1", _metadata(failure_count=0, status="active"))
    result = registry.record_failure("s1", degrade_after=3)
    assert result["status"] == "active"


# --- Status updates ---


def test_update_status(registry):
    registry.register("s1", _metadata(status="candidate"))
    registry.update_status("s1", "active")
    assert registry.get("s1")["status"] == "active"


# --- Record success ---


def test_record_success_increments_and_activates(registry):
    registry.register("s1", _metadata(success_count=2, status="stable"))
    registry.record_success("s1")
    skill = registry.get("s1")
    assert skill["success_count"] == 3
    assert skill["status"] == "active"


# --- Heal attempt ---


def test_record_heal_attempt(registry):
    registry.register("s1", _metadata())
    registry.record_heal_attempt("s1")
    registry.record_heal_attempt("s1")
    skill = registry.get("s1")
    assert skill["heal_attempt_count"] == 2


# --- For tenant chain ---


def test_for_tenant_returns_self(registry):
    result = registry.for_tenant("test")
    assert result is registry
    assert registry.tenant_id == "test"
