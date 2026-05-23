"""Tests for SDK client, timeline API/CLI, and skill gallery API/CLI."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# SDK Client Tests
# ---------------------------------------------------------------------------

class TestRazorClient:
    """Test RazorClient using mock httpx responses."""

    def _make_client(self):
        from razor.sdk.client import RazorClient
        client = RazorClient(base_url="http://test:8787", api_key="test-key")
        return client

    def test_headers_include_auth(self):
        client = self._make_client()
        headers = client._headers()
        assert headers["Authorization"] == "Bearer test-key"
        client.close()

    def test_headers_gateway_key(self):
        from razor.sdk.client import RazorClient
        client = RazorClient(base_url="http://test:8787", gateway_key="gw-key")
        headers = client._headers()
        assert headers["X-Razor-Key"] == "gw-key"
        client.close()

    def test_health_calls_correct_path(self):
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "ok"}
        client._client.request = MagicMock(return_value=mock_resp)
        result = client.health()
        assert result == {"status": "ok"}
        client._client.request.assert_called_once_with("GET", "/health", headers=client._headers())
        client.close()

    def test_run_posts_correct_payload(self):
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "completed", "summary": "done"}
        client._client.request = MagicMock(return_value=mock_resp)
        result = client.run("hello", mode="procedural", budget=0.5, metadata={"t": "v"})
        assert result["status"] == "completed"
        args, kwargs = client._client.request.call_args
        assert args[0] == "POST"
        assert args[1] == "/gateway/run"
        body = kwargs["json"]
        assert body["user_input"] == "hello"
        assert body["constraints"]["forced_mode"] == "procedural"
        assert body["budget"]["cost_ceiling_usd"] == 0.5
        assert body["metadata"] == {"t": "v"}
        client.close()

    def test_get_runs_calls_path(self):
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"count": 5, "items": []}
        client._client.request = MagicMock(return_value=mock_resp)
        result = client.get_runs(limit=10)
        assert result["count"] == 5
        client._client.request.assert_called_once_with(
            "GET", "/control/runs", headers=client._headers(), params={"limit": 10}
        )
        client.close()

    def test_get_bench_with_task_type(self):
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"count": 0, "items": []}
        client._client.request = MagicMock(return_value=mock_resp)
        client.get_bench(task_type="code_review", limit=5)
        client._client.request.assert_called_once_with(
            "GET", "/control/bench", headers=client._headers(),
            params={"limit": 5, "task_type": "code_review"}
        )
        client.close()

    def test_get_proof_calls_path(self):
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"trace_id": "abc", "proof": {}, "trace": {}}
        client._client.request = MagicMock(return_value=mock_resp)
        result = client.get_proof("abc")
        assert result["trace_id"] == "abc"
        client._client.request.assert_called_once_with(
            "GET", "/control/proof/abc", headers=client._headers()
        )
        client.close()

    def test_get_timeline_calls_path(self):
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"trace_id": "abc", "steps": 3, "events": []}
        client._client.request = MagicMock(return_value=mock_resp)
        result = client.get_timeline("abc")
        assert result["steps"] == 3
        client.close()

    def test_get_skills_calls_path(self):
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"total": 2, "by_status": {"active": []}}
        client._client.request = MagicMock(return_value=mock_resp)
        result = client.get_skills()
        assert result["total"] == 2
        client.close()

    def test_error_raises_razor_error(self):
        from razor.sdk.client import RazorError
        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_resp.json.return_value = {"detail": "not found"}
        mock_resp.text = "not found"
        client._client.request = MagicMock(return_value=mock_resp)
        with pytest.raises(RazorError) as exc_info:
            client.health()
        assert exc_info.value.status_code == 404
        assert "not found" in exc_info.value.detail
        client.close()

    def test_context_manager(self):
        from razor.sdk.client import RazorClient
        with RazorClient(base_url="http://test:8787") as client:
            assert client is not None


# ---------------------------------------------------------------------------
# Tracer timeline helper
# ---------------------------------------------------------------------------

class TestTracerTimeline:
    """Test that tracer.get_trace returns properly ordered events."""

    def test_tracer_emit_and_get_trace(self, tmp_path):
        from razor.observability.tracer import Tracer
        tracer = Tracer(db_path=str(tmp_path / "traces.db"))
        # Emit 3 events with different components
        for comp, status in [("intake", "ok"), ("planner", "ok"), ("execution", "completed")]:
            tracer.emit({
                "trace_id": "test-trace",
                "task_id": "test-task",
                "component": comp,
                "event": f"{comp}_event",
                "status": status,
                "metadata": {"tenant_id": "system"},
            })
        events = tracer.get_trace("test-trace")
        assert len(events) == 3
        assert events[0]["component"] == "intake"
        assert events[1]["component"] == "planner"
        assert events[2]["component"] == "execution"
