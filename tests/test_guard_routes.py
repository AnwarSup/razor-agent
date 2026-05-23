"""Tests for razor.api.routes.guard — guard decision recording + history."""

from __future__ import annotations

import os
import pytest
from unittest.mock import patch

os.environ.setdefault("RAZOR_API_TOKEN", "test-token-123")

from fastapi.testclient import TestClient
from fastapi import FastAPI
from razor.api.routes.guard import router, _record_guard_decision
from razor.api.deps import state_db


@pytest.fixture
def app():
    """Create minimal FastAPI app with guard router only."""
    _app = FastAPI()
    _app.include_router(router)
    return _app


@pytest.fixture
def client(app):
    """Create test client."""
    return TestClient(app)


def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer test-token-123"}


class TestRecordGuardDecision:
    """Direct function test for _record_guard_decision()."""

    def test_records_and_returns_decision(self):
        result = _record_guard_decision("task-abc", "approve", tenant_id="t1")
        assert result["task_id"] == "task-abc"
        assert result["decision"] == "approve"
        assert result["tenant_id"] == "t1"
        assert result["status"] == "recorded"
        assert "timestamp" in result

    def test_default_tenant_system(self):
        result = _record_guard_decision("task-xyz", "deny")
        assert result["tenant_id"] == "system"

    def test_decision_persisted_in_db(self):
        _record_guard_decision("persist-1", "approve", tenant_id="t2")
        with state_db.read() as conn:
            row = conn.execute(
                "SELECT decision FROM guard_decisions WHERE task_id = ?",
                ("persist-1",)
            ).fetchone()
        assert row is not None
        assert row[0] == "approve"


class TestGuardApproveEndpoint:
    def test_approve_requires_auth(self, client):
        r = client.post("/guard/approve/task-1")
        assert r.status_code in (401, 403, 422)

    def test_approve_success(self, client):
        r = client.post("/guard/approve/task-1", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["decision"] == "approve"
        assert data["task_id"] == "task-1"
        assert data["status"] == "recorded"


class TestGuardDenyEndpoint:
    def test_deny_requires_auth(self, client):
        r = client.post("/guard/deny/task-2")
        assert r.status_code in (401, 403, 422)

    def test_deny_success(self, client):
        r = client.post("/guard/deny/task-2", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["decision"] == "deny"
        assert data["task_id"] == "task-2"


class TestGuardHistoryEndpoint:
    def test_history_requires_auth(self, client):
        r = client.get("/guard/task-1")
        assert r.status_code in (401, 403, 422)

    def test_history_returns_items(self, client):
        # Seed data
        _record_guard_decision("hist-task", "approve", tenant_id="t3")
        _record_guard_decision("hist-task", "deny", tenant_id="t3")
        r = client.get("/guard/hist-task", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["count"] >= 2
        assert len(data["items"]) >= 2

    def test_history_with_tenant_filter(self, client):
        _record_guard_decision("filter-task", "approve", tenant_id="filter-t")
        r = client.get("/guard/filter-task?tenant_id=filter-t", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["count"] >= 1
        for item in data["items"]:
            assert item["tenant_id"] == "filter-t"

    def test_history_empty_task(self, client):
        r = client.get("/guard/nonexistent-task-id-999", headers=_auth())
        assert r.status_code == 200
        data = r.json()
        assert data["count"] == 0
        assert data["items"] == []
