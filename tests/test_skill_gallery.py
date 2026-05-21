"""Tests for skill gallery API and registry list_all."""

from __future__ import annotations

import json
from fastapi.testclient import TestClient

from razor.api.server import app
from razor.api import deps
from razor.memory.procedural import SkillRegistry
from click.testing import CliRunner
from razor.cli import main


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


def test_api_skills_gallery_sort_filter(tmp_path, monkeypatch):
    registry = _tmp_registry(tmp_path)
    registry.register(
        "s1",
        {"title": "active skill", "status": "active", "stability_score": 0.9, "success_count": 5, "failure_count": 0, "created_at": "2024-01-01",
         "usage_count": 10, "rating": 4.5, "tags": ["infra", "deploy"], "author": "system"},
    )
    registry.register(
        "s2",
        {"title": "candidate skill", "status": "candidate", "stability_score": 0.5, "success_count": 1, "failure_count": 0, "created_at": "2024-01-02",
         "usage_count": 2, "rating": 3.0, "tags": ["data"], "author": "alice"},
    )
    registry.register(
        "s3",
        {"title": "degraded skill", "status": "degraded", "stability_score": 0.2, "success_count": 2, "failure_count": 3, "created_at": "2024-01-03",
         "usage_count": 20, "rating": 1.5, "tags": ["infra"], "author": "system"},
    )
    monkeypatch.setattr(deps.engine.skill_registry, "_db", registry._db)
    monkeypatch.setattr(deps.engine.skill_registry, "tenant_id", registry.tenant_id)

    resp = client.get("/control/skills/gallery?sort=usage_count&order=desc")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 3
    ids = [s["skill_id"] for s in data["items"]]
    assert ids == ["s3", "s1", "s2"]

    resp = client.get("/control/skills/gallery?status=active")
    assert resp.status_code == 200
    assert resp.json()["count"] == 1

    resp = client.get("/control/skills/gallery?tag=infra")
    assert resp.status_code == 200
    assert resp.json()["count"] == 2

    resp = client.get("/control/skills/gallery?author=alice")
    assert resp.status_code == 200
    assert resp.json()["count"] == 1
    assert resp.json()["items"][0]["skill_id"] == "s2"

    resp = client.get("/control/skills/gallery?min_rating=3.0")
    assert resp.status_code == 200
    assert resp.json()["count"] == 2


def test_cli_skills_gallery_json(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from razor.config import RazorConfig
    cfg = RazorConfig.default()
    cfg.to_file(tmp_path / "config.yaml")

    from razor.runtime.engine import ExecutionEngine
    engine = ExecutionEngine(config=cfg)
    engine.skill_registry.register(
        "sg1",
        {"title": "test skill", "status": "active", "stability_score": 0.8, "success_count": 3, "failure_count": 0,
         "usage_count": 5, "rating": 4.2, "tags": ["test"], "author": "system", "created_at": "2024-01-01"},
    )
    runner = CliRunner()
    result = runner.invoke(main, ["-c", str(tmp_path / "config.yaml"), "skills", "gallery", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["count"] >= 1
    ids = {s["skill_id"] for s in data["items"]}
    assert "sg1" in ids


def test_cli_export_gallery(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from razor.config import RazorConfig
    cfg = RazorConfig.default()
    cfg.to_file(tmp_path / "config.yaml")

    from razor.runtime.engine import ExecutionEngine
    engine = ExecutionEngine(config=cfg)
    engine.skill_registry.register(
        "sg2",
        {"title": "export skill", "status": "active", "stability_score": 0.7, "success_count": 1, "failure_count": 0,
         "usage_count": 3, "rating": 3.5, "tags": ["export"], "author": "system", "created_at": "2024-02-01"},
    )
    out = tmp_path / "gallery.html"
    runner = CliRunner()
    result = runner.invoke(main, ["-c", str(tmp_path / "config.yaml"), "export-gallery", "--output", str(out)])
    assert result.exit_code == 0, result.output
    assert out.exists()
    content = out.read_text()
    assert "Razor Skill Gallery" in content
    assert "chart.js" in content
    assert "sg2" in content
    assert "export skill" in content
