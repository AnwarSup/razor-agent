"""Tests for Phase 2: skill versioning, rollback, auto-invalidation, plugin system."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from razor.memory.procedural import SkillRegistry


# ---------------------------------------------------------------------------
# Skill Versioning + Rollback
# ---------------------------------------------------------------------------

class TestSkillVersioning:
    """Skill version tracking and rollback."""

    def test_register_increments_version(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "v1", "status": "candidate"})
        skill = reg.get("s1")
        assert skill["version"] == 1

        reg.register("s1", {"title": "v2", "status": "active"})
        skill = reg.get("s1")
        assert skill["version"] == 2
        assert skill["title"] == "v2"

    def test_register_snapshots_previous_version(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "original", "status": "candidate"})
        reg.register("s1", {"title": "updated", "status": "active"})

        versions = reg.get_versions("s1")
        assert len(versions) == 1
        assert versions[0]["title"] == "original"

    def test_rollback_to_previous(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "v1", "stability_score": 0.9})
        reg.register("s1", {"title": "v2", "stability_score": 0.5})

        result = reg.rollback("s1")
        assert result is True
        skill = reg.get("s1")
        assert skill["title"] == "v1"
        assert skill["version"] == 1

    def test_rollback_fails_no_previous(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "only_version"})
        result = reg.rollback("s1")
        assert result is False

    def test_rollback_specific_version(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "v1"})
        reg.register("s1", {"title": "v2"})
        reg.register("s1", {"title": "v3"})

        # Rollback to version 1
        result = reg.rollback("s1", to_version=1)
        assert result is True
        skill = reg.get("s1")
        assert skill["title"] == "v1"


# ---------------------------------------------------------------------------
# Auto-invalidation
# ---------------------------------------------------------------------------

class TestAutoInvalidation:
    """Auto-invalidation of stale/failed skills."""

    def test_high_failure_rate_invalidation(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "failing", "status": "active", "success_count": 1, "failure_count": 10})

        invalidated = reg.auto_invalidate()
        assert "s1" in invalidated
        skill = reg.get("s1")
        assert skill["status"] == "failed"

    def test_no_success_many_failures(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "never_works", "status": "candidate", "success_count": 0, "failure_count": 5})

        invalidated = reg.auto_invalidate()
        assert "s1" in invalidated
        skill = reg.get("s1")
        assert skill["status"] == "failed"

    def test_active_skills_not_invalidated(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "good", "status": "active", "success_count": 20, "failure_count": 1})

        invalidated = reg.auto_invalidate()
        assert "s1" not in invalidated
        skill = reg.get("s1")
        assert skill["status"] == "active"

    def test_stale_non_active_skill(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {
            "title": "old", "status": "candidate",
            "success_count": 2, "failure_count": 0,
            "last_used_at": time.time() - (60 * 86400),  # 60 days ago
        })

        invalidated = reg.auto_invalidate(stale_days=30)
        assert "s1" in invalidated
        skill = reg.get("s1")
        assert skill["status"] == "inactive"

    def test_custom_failure_rate_threshold(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "borderline", "status": "active", "success_count": 3, "failure_count": 7})

        # With 0.5 threshold, 70% failure rate should invalidate
        invalidated = reg.auto_invalidate(max_failure_rate=0.5)
        assert "s1" in invalidated

        # With 0.9 threshold, 70% failure rate should NOT invalidate
        reg.register("s2", {"title": "ok", "status": "active", "success_count": 3, "failure_count": 7})
        invalidated = reg.auto_invalidate(max_failure_rate=0.9)
        assert "s2" not in invalidated


# ---------------------------------------------------------------------------
# record_success tracks last_used_at
# ---------------------------------------------------------------------------

class TestRecordSuccessTracking:
    """record_success should update last_used_at and total_uses."""

    def test_record_success_updates_usage(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "test"})
        reg.record_success("s1")
        skill = reg.get("s1")
        assert skill["total_uses"] == 1
        assert skill["last_used_at"] is not None
        assert skill["last_used_at"] > 0

    def test_record_success_increments_uses(self, tmp_path):
        reg = SkillRegistry(db_path=str(tmp_path / "skills.db"))
        reg.register("s1", {"title": "test"})
        for _ in range(5):
            reg.record_success("s1")
        skill = reg.get("s1")
        assert skill["total_uses"] == 5


# ---------------------------------------------------------------------------
# Plugin Loader
# ---------------------------------------------------------------------------

class TestPluginLoader:
    """Plugin discovery and loading."""

    def test_discover_empty_dir(self, tmp_path):
        from razor.plugins.loader import PluginLoader
        loader = PluginLoader(engine=None, plugin_dir=tmp_path / "plugins")
        discovered = loader.discover()
        assert discovered == []

    def test_discover_finds_py_files(self, tmp_path):
        from razor.plugins.loader import PluginLoader
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        (plugin_dir / "my_plugin.py").write_text("PLUGIN_NAME = 'test'\ndef register(engine): pass")
        (plugin_dir / "_private.py").write_text("# should be skipped")

        loader = PluginLoader(engine=None, plugin_dir=plugin_dir)
        discovered = loader.discover()
        assert "my_plugin" in discovered
        assert "_private" not in discovered

    def test_load_plugin_calls_register(self, tmp_path):
        from razor.plugins.loader import PluginLoader
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        (plugin_dir / "test_plugin.py").write_text(
            "PLUGIN_NAME = 'test'\nPLUGIN_VERSION = '1.0.0'\n"
            "PLUGIN_DESCRIPTION = 'A test plugin'\n"
            "def register(engine):\n    engine._plugin_called = True\n"
        )

        class FakeEngine:
            _plugin_called = False

        engine = FakeEngine()
        loader = PluginLoader(engine=engine, plugin_dir=plugin_dir)
        results = loader.load_all()
        assert results.get("test_plugin") is True
        assert engine._plugin_called is True

    def test_load_plugin_captures_version(self, tmp_path):
        from razor.plugins.loader import PluginLoader
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        (plugin_dir / "ver_plugin.py").write_text(
            "PLUGIN_NAME = 'ver'\nPLUGIN_VERSION = '2.3.1'\nPLUGIN_DESCRIPTION = 'versioned'\n"
        )

        loader = PluginLoader(engine=None, plugin_dir=plugin_dir)
        loader.load_all()
        plugins = loader.list_plugins()
        assert len(plugins) == 1
        assert plugins[0]["version"] == "2.3.1"
        assert plugins[0]["description"] == "versioned"
        assert plugins[0]["loaded"] is True

    def test_load_bad_plugin_captures_error(self, tmp_path):
        from razor.plugins.loader import PluginLoader
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        (plugin_dir / "bad_plugin.py").write_text("raise ValueError('intentional error')")

        loader = PluginLoader(engine=None, plugin_dir=plugin_dir)
        results = loader.load_all()
        assert results.get("bad_plugin") is False
        plugins = loader.list_plugins()
        assert plugins[0]["error"] is not None
        assert "intentional error" in plugins[0]["error"]

    def test_unload_plugin(self, tmp_path):
        from razor.plugins.loader import PluginLoader
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        (plugin_dir / "unload_me.py").write_text("PLUGIN_NAME = 'unload'\ndef register(engine): pass")

        loader = PluginLoader(engine=None, plugin_dir=plugin_dir)
        loader.load_all()
        assert loader.plugins["unload_me"].loaded is True

        result = loader.unload("unload_me")
        assert result is True
        assert loader.plugins["unload_me"].loaded is False
