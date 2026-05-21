"""Tests for telemetry insights, record_run, and CLI/API endpoints."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from razor.api import deps
from razor.api.server import app
from razor.cli import main
from razor.observability.telemetry import Telemetry

client = TestClient(app)


class TestTelemetryInsights:
    def test_record_task_backfills_run(self):
        tel = Telemetry()
        tel.record_task(
            mode="agentic",
            tokens_in=100,
            tokens_out=50,
            cost_usd=0.01,
            tokens_saved=20,
            cost_saved_usd=0.002,
            delta_reuse=1,
            provider="openai",
            task_type="coding",
            status="completed",
            latency_ms=500,
        )
        insights = tel.insights()
        assert insights["savings_summary"]["total_runs"] == 1
        assert insights["savings_summary"]["cost_usd_total"] == 0.01
        assert insights["savings_summary"]["cost_saved_usd_total"] == 0.002
        assert insights["breakdown_by_provider"]["openai"]["runs"] == 1
        assert insights["breakdown_by_mode"]["agentic"]["runs"] == 1
        assert len(insights["top_tasks"]) == 1
        assert insights["efficiency_metrics"]["avg_cost_per_run_usd"] == 0.01

    def test_record_run_enriches_breakdowns(self):
        tel = Telemetry()
        tel.record_run({
            "mode": "hybrid",
            "provider": "anthropic",
            "task_type": "debugging",
            "status": "completed",
            "tokens_in": 200,
            "tokens_out": 80,
            "cost_usd": 0.02,
            "tokens_saved": 40,
            "cost_saved_usd": 0.004,
            "delta_reuse": 2,
            "latency_ms": 300,
        })
        insights = tel.insights()
        assert insights["breakdown_by_provider"]["anthropic"]["runs"] == 1
        assert insights["breakdown_by_mode"]["hybrid"]["runs"] == 1
        assert insights["top_tasks"][0]["task"] == "debugging"

    def test_period_filtering(self):
        tel = Telemetry()
        old = datetime.now(timezone.utc) - timedelta(days=10)
        recent = datetime.now(timezone.utc) - timedelta(hours=1)
        tel.record_run({
            "mode": "agentic", "provider": "old", "task_type": "general",
            "status": "completed", "tokens_in": 10, "tokens_out": 5,
            "cost_usd": 0.001, "timestamp": old,
        })
        tel.record_run({
            "mode": "procedural", "provider": "procedural", "task_type": "general",
            "status": "completed", "tokens_in": 0, "tokens_out": 0,
            "cost_usd": 0.0, "timestamp": recent,
        })
        all_insights = tel.insights(period="all")
        assert all_insights["savings_summary"]["total_runs"] == 2
        day_insights = tel.insights(period="24h")
        assert day_insights["savings_summary"]["total_runs"] == 1

    def test_insights_empty(self):
        tel = Telemetry()
        insights = tel.insights()
        assert insights["savings_summary"]["total_runs"] == 0
        assert insights["efficiency_metrics"]["avg_cost_per_run_usd"] == 0.0

    def test_telemetry_reset(self):
        tel = Telemetry()
        tel.record_run({"mode": "agentic", "provider": "x", "task_type": "y",
                         "status": "done", "tokens_in": 1, "tokens_out": 1, "cost_usd": 0.0})
        assert tel.insights()["savings_summary"]["total_runs"] == 1
        tel.reset()
        assert tel.insights()["savings_summary"]["total_runs"] == 0


class TestInsightsCLI:
    def test_insights_text_output(self, monkeypatch):
        monkeypatch.setattr(
            "razor.observability.telemetry.Telemetry.insights",
            lambda self, period="all": {
                "period": period,
                "savings_summary": {
                    "total_runs": 1,
                    "tokens_input_total": 10,
                    "tokens_output_total": 5,
                    "tokens_saved_total": 2,
                    "cost_usd_total": 0.001,
                    "cost_saved_usd_total": 0.0005,
                    "gross_cost_without_savings_usd": 0.0015,
                    "savings_rate": 0.333333,
                },
                "breakdown_by_provider": {"test": {"runs": 1, "tokens": 15, "tokens_saved": 2, "cost_usd": 0.001, "cost_saved_usd": 0.0005}},
                "breakdown_by_mode": {"agentic": {"runs": 1, "tokens": 15, "tokens_saved": 2, "cost_usd": 0.001, "cost_saved_usd": 0.0005}},
                "top_tasks": [{"task": "test task", "runs": 1, "tokens": 15, "tokens_saved": 2, "cost_usd": 0.001, "cost_saved_usd": 0.0005}],
                "efficiency_metrics": {
                    "avg_cost_per_run_usd": 0.001,
                    "avg_tokens_per_run": 15.0,
                    "cost_per_1k_tokens_usd": 0.066667,
                    "token_savings_rate": 0.117647,
                    "successful_runs": 1,
                    "failed_runs": 0,
                    "blocked_runs": 0,
                    "delta_reuse_total": 1,
                    "avg_latency_ms": 100.0,
                },
            },
        )
        runner = CliRunner()
        result = runner.invoke(main, ["insights"])
        assert result.exit_code == 0
        assert "Cost Insights" in result.output
        assert "Savings Rate" in result.output

    def test_insights_json(self, monkeypatch):
        monkeypatch.setattr(
            "razor.observability.telemetry.Telemetry.insights",
            lambda self, period="all": {
                "period": "all",
                "savings_summary": {"total_runs": 0},
                "breakdown_by_provider": {},
                "breakdown_by_mode": {},
                "top_tasks": [],
                "efficiency_metrics": {"avg_cost_per_run_usd": 0.0},
            },
        )
        runner = CliRunner()
        result = runner.invoke(main, ["insights", "--format", "json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["period"] == "all"
        assert data["savings_summary"]["total_runs"] == 0

    def test_insights_period_cli(self, monkeypatch):
        captured_period = []

        def fake_insights(self, period="all"):
            captured_period.append(period)
            return {
                "period": period,
                "savings_summary": {"total_runs": 0},
                "breakdown_by_provider": {},
                "breakdown_by_mode": {},
                "top_tasks": [],
                "efficiency_metrics": {"avg_cost_per_run_usd": 0.0},
            }

        monkeypatch.setattr("razor.observability.telemetry.Telemetry.insights", fake_insights)
        runner = CliRunner()
        runner.invoke(main, ["insights", "--period", "7d"])
        assert captured_period == ["7d"]


class TestInsightsAPI:
    def test_get_insights_all(self, monkeypatch):
        monkeypatch.setattr(
            deps.engine.telemetry,
            "insights",
            lambda period="all": {
                "period": period,
                "savings_summary": {"total_runs": 1, "cost_usd_total": 0.01},
                "breakdown_by_provider": {},
                "breakdown_by_mode": {},
                "top_tasks": [],
                "efficiency_metrics": {"avg_cost_per_run_usd": 0.01},
            },
        )
        resp = client.get("/control/insights")
        assert resp.status_code == 200
        data = resp.json()
        assert data["period"] == "all"
        assert data["savings_summary"]["total_runs"] == 1

    def test_get_insights_period(self, monkeypatch):
        monkeypatch.setattr(
            deps.engine.telemetry,
            "insights",
            lambda period="all": {
                "period": period,
                "savings_summary": {"total_runs": 0},
                "breakdown_by_provider": {},
                "breakdown_by_mode": {},
                "top_tasks": [],
                "efficiency_metrics": {},
            },
        )
        resp = client.get("/control/insights?period=24h")
        assert resp.status_code == 200
        assert resp.json()["period"] == "24h"

    def test_get_insights_bad_period(self):
        resp = client.get("/control/insights?period=bad")
        assert resp.status_code == 400

    def test_get_insights_includes_recommendations(self):
        resp = client.get("/control/insights")
        assert resp.status_code == 200
        data = resp.json()
        assert "recommendations" in data
        assert isinstance(data["recommendations"], list)

    def test_get_recommendations_endpoint(self):
        resp = client.get("/control/insights/recommendations")
        assert resp.status_code == 200
        data = resp.json()
        assert "recommendations" in data
        assert isinstance(data["recommendations"], list)
        assert data["period"] == "all"

    def test_get_recommendations_period(self):
        resp = client.get("/control/insights/recommendations?period=24h")
        assert resp.status_code == 200
        assert resp.json()["period"] == "24h"
