"""Tests for skill gallery API and registry list_all."""

from __future__ import annotations

from fastapi.testclient import TestClient

from razor.api.server import app
from razor.api import deps
from razor.memory.procedural import SkillRegistry


client = TestClient(app)


def _tmp_registry(tmp_path) -> SkillRegistry:
    return SkillRegistry(db_path=str(tmp_path / "skills.db"))


def test_registry_list_all_returns_all_statuses(tmp_path):
    registry = _tmp_registry(tmp_path)
    registry.register(
        "s1",
        {"title": "active skill", "status": "active", "stability_score": 0.9, "success_count": 5, "failure_count": 0, "created_at": "2024-01-01"},
    )
    registry.register(
        "s2",
        {"title": "candidate skill", "status": "candidate", "stability_score": 0.5, "success_count": 1, "failure_count": 0, "created_at": "2024-01-02"},
    )
    registry.register(
        "s3",
        {"title": "degraded skill", "status": "degraded", "stability_score": 0.2, "success_count": 2, "failure_count": 3, "created_at": "2024-01-03"},
    )
    all_skills = registry.list_all()
    ids = {s["skill_id"] for s in all_skills}
    assert ids == {"s1", "s2", "s3"}

    active = registry.list_all(status="active")
    assert len(active) == 1
    assert active[0]["status"] == "active"

    failed = registry.list_all(status="failed")
    assert failed == []


def test_api_skills_grouped_by_status(tmp_path, monkeypatch):
    registry = _tmp_registry(tmp_path)
    registry.register(
        "s1",
        {"title": "active skill", "status": "active", "stability_score": 0.9, "success_count": 5, "failure_count": 0, "created_at": "2024-01-01"},
    )
    registry.register(
        "s2",
        {"title": "candidate skill", "status": "candidate", "stability_score": 0.5, "success_count": 1, "failure_count": 0, "created_at": "2024-01-02"},
    )
    monkeypatch.setattr(deps.engine.skill_registry, "_db", registry._db)
    monkeypatch.setattr(deps.engine.skill_registry, "tenant_id", registry.tenant_id)

    resp = client.get("/control/skills")
    assert resp.status_code == 200
    data = resp.json()
    assert "active" in data
    assert "candidate" in data
    assert len(data["active"]) == 1
    assert data["active"][0]["skill_id"] == "s1"
    assert len(data["candidate"]) == 1
    assert data["candidate"][0]["skill_id"] == "s2"
