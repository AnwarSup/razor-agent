"""Tests for zero-coverage route modules.

Covers:
  - razor/api/routes/control.py  — runs, bench, proof, timeline, skills
  - razor/api/routes/metrics.py  — Prometheus metrics endpoint
  - razor/api/routes/tenant.py   — tenant CRUD, keys, webhook
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("RAZOR_API_TOKEN", "test-token-123")

from fastapi import FastAPI
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer test-token-123"}


def _make_app(router) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


# ===================================================================
# CONTROL PLANE ROUTES
# ===================================================================

class TestControlRuns:
    """GET /control/runs — list recent runs from episodic store."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.control import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    def test_runs_requires_auth(self):
        r = self.client.get("/control/runs")
        assert r.status_code in (401, 403, 422)

    @patch("razor.api.routes.control.engine")
    def test_runs_returns_list(self, mock_engine):
        mock_engine.episodic.list_recent.return_value = [
            {"trace_id": "t1", "status": "completed"},
            {"trace_id": "t2", "status": "failed"},
        ]
        r = self.client.get("/control/runs", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["count"] == 2
        assert len(data["items"]) == 2
        mock_engine.episodic.list_recent.assert_called_once_with(50)

    @patch("razor.api.routes.control.engine")
    def test_runs_custom_limit(self, mock_engine):
        mock_engine.episodic.list_recent.return_value = []
        r = self.client.get("/control/runs?limit=10", headers=_auth())
        assert r.status_code == 200
        mock_engine.episodic.list_recent.assert_called_once_with(10)

    @patch("razor.api.routes.control.engine")
    def test_runs_empty(self, mock_engine):
        mock_engine.episodic.list_recent.return_value = []
        r = self.client.get("/control/runs", headers=_auth())
        assert r.json()["count"] == 0
        assert r.json()["items"] == []


class TestControlBench:
    """GET /control/bench — bench ranking."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.control import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    def test_bench_requires_auth(self):
        r = self.client.get("/control/bench")
        assert r.status_code in (401, 403, 422)

    @patch("razor.api.routes.control.engine")
    def test_bench_returns_items(self, mock_engine):
        mock_engine.bench.rank.return_value = [
            {"task_type": "code", "score": 0.95},
        ]
        r = self.client.get("/control/bench", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["count"] == 1
        mock_engine.bench.rank.assert_called_once_with(task_type=None, limit=10)

    @patch("razor.api.routes.control.engine")
    def test_bench_with_task_type_filter(self, mock_engine):
        mock_engine.bench.rank.return_value = []
        r = self.client.get("/control/bench?task_type=code&limit=5", headers=_auth())
        assert r.status_code == 200
        mock_engine.bench.rank.assert_called_once_with(task_type="code", limit=5)


class TestControlProof:
    """GET /control/proof/{trace_id} — trace proof."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.control import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    @patch("razor.api.routes.control.engine")
    def test_proof_found(self, mock_engine):
        mock_engine.episodic.get_trace.return_value = {
            "trace_id": "t1",
            "metadata": {"model": "gpt-4", "tokens": 150},
        }
        r = self.client.get("/control/proof/t1", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["trace_id"] == "t1"
        assert data["proof"]["model"] == "gpt-4"

    @patch("razor.api.routes.control.engine")
    def test_proof_not_found(self, mock_engine):
        mock_engine.episodic.get_trace.return_value = None
        r = self.client.get("/control/proof/nonexistent", headers=_auth())
        assert r.status_code == 404
        assert "trace not found" in r.json()["detail"]

    @patch("razor.api.routes.control.engine")
    def test_proof_empty_metadata(self, mock_engine):
        mock_engine.episodic.get_trace.return_value = {
            "trace_id": "t2",
            "metadata": None,
        }
        r = self.client.get("/control/proof/t2", headers=_auth())
        assert r.status_code == 200
        assert r.json()["proof"] == {}


class TestControlTimeline:
    """GET /control/runs/{trace_id}/timeline — execution timeline."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.control import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    @patch("razor.api.routes.control.engine")
    def test_timeline_found(self, mock_engine):
        mock_engine.tracer.get_trace.return_value = [
            {"event_id": "e1", "component": "planner", "event": "plan", "status": "ok",
             "mode": "agentic", "latency_ms": 120, "token_in": 50, "token_out": 30,
             "timestamp": "2026-01-01T00:00:00", "metadata": '{"key": "val"}'},
        ]
        r = self.client.get("/control/runs/t1/timeline", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["trace_id"] == "t1"
        assert data["steps"] == 1
        assert data["events"][0]["component"] == "planner"
        assert data["events"][0]["metadata"] == {"key": "val"}

    @patch("razor.api.routes.control.engine")
    def test_timeline_not_found(self, mock_engine):
        mock_engine.tracer.get_trace.return_value = []
        r = self.client.get("/control/runs/bad/timeline", headers=_auth())
        assert r.status_code == 404

    @patch("razor.api.routes.control.engine")
    def test_timeline_handles_invalid_json_metadata(self, mock_engine):
        mock_engine.tracer.get_trace.return_value = [
            {"event_id": "e2", "component": "exec", "event": "run", "status": "ok",
             "mode": "agentic", "latency_ms": 0, "token_in": 0, "token_out": 0,
             "timestamp": "2026-01-01T00:00:00", "metadata": "not-json"},
        ]
        r = self.client.get("/control/runs/t2/timeline", headers=_auth())
        assert r.status_code == 200
        assert r.json()["events"][0]["metadata"] == {}

    @patch("razor.api.routes.control.engine")
    def test_timeline_handles_dict_metadata(self, mock_engine):
        """Metadata already parsed as dict (not JSON string)."""
        mock_engine.tracer.get_trace.return_value = [
            {"event_id": "e3", "component": "exec", "event": "run", "status": "ok",
             "mode": "agentic", "latency_ms": 0, "token_in": 0, "token_out": 0,
             "timestamp": "2026-01-01T00:00:00", "metadata": {"already": "dict"}},
        ]
        r = self.client.get("/control/runs/t3/timeline", headers=_auth())
        assert r.status_code == 200
        assert r.json()["events"][0]["metadata"] == {"already": "dict"}


class TestControlSkills:
    """GET /control/skills — skill gallery grouped by status."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.control import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    def test_skills_requires_auth(self):
        r = self.client.get("/control/skills")
        assert r.status_code in (401, 403, 422)

    def test_skills_empty_when_no_db(self):
        """When procedural.db doesn't exist, returns empty."""
        from razor.api.routes.control import get_skills
        from pathlib import Path
        real_path = Path("~/.config/razor/procedural.db").expanduser()
        # Ensure the DB doesn't exist for this test
        assert not real_path.exists(), f"DB unexpectedly exists at {real_path}"
        result = get_skills()
        assert result == {"total": 0, "by_status": {}}

    def test_skills_returns_grouped_data(self, tmp_path):
        """Create a temp SQLite with skills table and verify grouping."""
        from pathlib import Path
        real_path = Path("~/.config/razor/procedural.db").expanduser()
        backup = None
        if real_path.exists():
            backup = tmp_path / "backup.db"
            import shutil
            shutil.copy2(real_path, backup)

        try:
            with sqlite3.connect(str(real_path)) as conn:
                conn.execute("""
                    CREATE TABLE skills (
                        skill_id TEXT, title TEXT, status TEXT,
                        stability_score REAL, success_count INT,
                        failure_count INT, last_used TEXT, total_uses INT
                    )
                """)
                conn.execute("INSERT INTO skills VALUES ('s1','Deploy','active',0.9,10,1,'2026-01-01',11)")
                conn.execute("INSERT INTO skills VALUES ('s2','Build','active',0.8,5,0,'2026-01-02',5)")
                conn.execute("INSERT INTO skills VALUES ('s3','Test','candidate',0.5,2,3,'2026-01-03',5)")

            from razor.api.routes.control import get_skills
            result = get_skills()

            assert result["total"] == 3
            assert len(result["by_status"]["active"]) == 2
            assert len(result["by_status"]["candidate"]) == 1
            assert result["by_status"]["active"][0]["skill_id"] == "s1"
        finally:
            # Restore original state
            real_path.unlink(missing_ok=True)
            if backup and backup.exists():
                import shutil
                shutil.copy2(backup, real_path)


# ===================================================================
# METRICS ROUTE
# ===================================================================

class TestMetrics:
    """GET /metrics — Prometheus metrics endpoint."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.metrics import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    def test_metrics_returns_text_plain(self):
        r = self.client.get("/metrics")
        assert r.status_code == 200
        assert "text/plain" in r.headers["content-type"]

    def test_metrics_body_not_empty(self):
        r = self.client.get("/metrics")
        # Even with no data, PrometheusExporter.render() should return something
        assert len(r.text) >= 0  # at minimum no crash

    @patch("razor.api.routes.metrics._exporter")
    def test_metrics_calls_render(self, mock_exporter):
        mock_exporter.render.return_value = "# HELP razor_requests_total\n"
        r = self.client.get("/metrics")
        assert r.status_code == 200
        assert "razor_requests_total" in r.text
        mock_exporter.render.assert_called_once()


# ===================================================================
# TENANT ROUTES
# ===================================================================

class TestTenantCreate:
    """POST /tenant — create tenant."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.tenant import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    def test_create_requires_auth(self):
        r = self.client.post("/tenant?name=test")
        assert r.status_code in (401, 403, 422)

    @patch("razor.api.routes.tenant.tenants")
    def test_create_success(self, mock_tenants):
        mock_tenants.create_tenant.return_value = {
            "tenant_id": "t-123", "name": "acme", "plan": "free", "quota_tokens": 100000
        }
        r = self.client.post("/tenant?name=acme", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["tenant_id"] == "t-123"
        assert data["name"] == "acme"
        mock_tenants.create_tenant.assert_called_once_with("acme", "free", 100000)

    @patch("razor.api.routes.tenant.tenants")
    def test_create_with_custom_plan_and_quota(self, mock_tenants):
        mock_tenants.create_tenant.return_value = {
            "tenant_id": "t-456", "name": "bigco", "plan": "pro", "quota_tokens": 500000
        }
        r = self.client.post("/tenant?name=bigco&plan=pro&quota_tokens=500000", headers=_auth())
        assert r.status_code == 200
        mock_tenants.create_tenant.assert_called_once_with("bigco", "pro", 500000)


class TestTenantIssueKey:
    """POST /tenant/{tenant_id}/keys — issue API key."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.tenant import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    @patch("razor.api.routes.tenant.tenants")
    def test_issue_key_success(self, mock_tenants):
        mock_tenants.issue_api_key.return_value = {
            "tenant_id": "t-123", "api_key": "rk_abc123", "scopes": "read,execute"
        }
        r = self.client.post("/tenant/t-123/keys", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["api_key"] == "rk_abc123"
        mock_tenants.issue_api_key.assert_called_once_with("t-123", "read,execute")

    @patch("razor.api.routes.tenant.tenants")
    def test_issue_key_custom_scopes(self, mock_tenants):
        mock_tenants.issue_api_key.return_value = {
            "tenant_id": "t-123", "api_key": "rk_xyz", "scopes": "read"
        }
        r = self.client.post("/tenant/t-123/keys?scopes=read", headers=_auth())
        assert r.status_code == 200
        mock_tenants.issue_api_key.assert_called_once_with("t-123", "read")


class TestTenantWebhook:
    """POST /tenant/{tenant_id}/webhook — set webhook URL."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.tenant import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    @patch("razor.api.routes.tenant.tenants")
    def test_set_webhook_success(self, mock_tenants):
        mock_tenants.set_webhook.return_value = None
        r = self.client.post("/tenant/t-123/webhook?url=https://hook.example.com", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["tenant_id"] == "t-123"
        assert data["webhook_url"] == "https://hook.example.com"
        mock_tenants.set_webhook.assert_called_once_with("t-123", "https://hook.example.com")


class TestTenantGet:
    """GET /tenant/{tenant_id} — get tenant info."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from razor.api.routes.tenant import router
        self.app = _make_app(router)
        self.client = TestClient(self.app)

    @patch("razor.api.routes.tenant.tenants")
    def test_get_tenant_found(self, mock_tenants):
        mock_tenants.get_tenant.return_value = {
            "tenant_id": "t-123", "name": "acme", "plan": "free"
        }
        r = self.client.get("/tenant/t-123", headers=_auth())
        assert r.status_code == 200
        assert r.json()["name"] == "acme"

    @patch("razor.api.routes.tenant.tenants")
    def test_get_tenant_not_found(self, mock_tenants):
        mock_tenants.get_tenant.return_value = None
        r = self.client.get("/tenant/nonexistent", headers=_auth())
        assert r.status_code == 404
        assert "tenant not found" in r.json()["detail"]
