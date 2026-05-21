"""Telemetry and metrics collection."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any


class Telemetry:
    """In-memory telemetry collector (can export to Prometheus/etc)."""

    def __init__(self):
        self._metrics: dict[str, Any] = {
            "tasks_total": 0,
            "tasks_procedural": 0,
            "tasks_hybrid": 0,
            "tasks_agentic": 0,
            "tokens_input_total": 0,
            "tokens_output_total": 0,
            "cost_usd_total": 0.0,
            "tokens_saved_total": 0,
            "cost_saved_usd_total": 0.0,
            "delta_reuse_total": 0,
            "skills_active": 0,
            "skills_promoted": 0,
            "policy_denials": 0,
            "breakdown_by_provider": {},
            "breakdown_by_mode": {},
            "breakdown_by_task": {},
        }
        self._runs: list[dict[str, Any]] = []

    def record_task(
        self,
        mode: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        tokens_saved: int = 0,
        cost_saved_usd: float = 0.0,
        delta_reuse: int = 0,
        provider: str | None = None,
        task: str | None = None,
        task_type: str | None = None,
        status: str | None = None,
        latency_ms: int = 0,
        timestamp: datetime | None = None,
    ) -> None:
        self.record_run(
            {
                "mode": mode,
                "provider": provider or "unknown",
                "task": task or task_type or "unknown",
                "task_type": task_type or task or "unknown",
                "status": status or "unknown",
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "cost_usd": cost_usd,
                "tokens_saved": tokens_saved,
                "cost_saved_usd": cost_saved_usd,
                "delta_reuse": delta_reuse,
                "latency_ms": latency_ms,
                "timestamp": timestamp or datetime.now(timezone.utc),
            }
        )

    def record_run(self, run: dict[str, Any]) -> None:
        """Record one execution run and update aggregate insight counters."""
        mode = str(run.get("mode") or "unknown")
        provider = str(run.get("provider") or "unknown")
        task = str(run.get("task_type") or run.get("task") or "unknown")
        tokens_in = int(run.get("tokens_in", 0) or 0)
        tokens_out = int(run.get("tokens_out", 0) or 0)
        cost_usd = float(run.get("cost_usd", 0.0) or 0.0)
        tokens_saved = int(run.get("tokens_saved", 0) or 0)
        cost_saved_usd = float(run.get("cost_saved_usd", 0.0) or 0.0)
        delta_reuse = int(run.get("delta_reuse", 0) or 0)
        latency_ms = int(run.get("latency_ms", 0) or 0)
        status = str(run.get("status") or "unknown")
        timestamp = run.get("timestamp") or datetime.now(timezone.utc)
        if isinstance(timestamp, str):
            timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)

        normalized = {
            "mode": mode,
            "provider": provider,
            "task": task,
            "status": status,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": cost_usd,
            "tokens_saved": tokens_saved,
            "cost_saved_usd": cost_saved_usd,
            "delta_reuse": delta_reuse,
            "latency_ms": latency_ms,
            "timestamp": timestamp,
        }
        self._runs.append(normalized)

        self._metrics["tasks_total"] += 1
        self._metrics.setdefault(f"tasks_{mode}", 0)
        self._metrics[f"tasks_{mode}"] += 1
        self._metrics["tokens_input_total"] += tokens_in
        self._metrics["tokens_output_total"] += tokens_out
        self._metrics["cost_usd_total"] += cost_usd
        self._metrics["tokens_saved_total"] += tokens_saved
        self._metrics["cost_saved_usd_total"] += cost_saved_usd
        self._metrics["delta_reuse_total"] += delta_reuse
        self._increment_breakdown("breakdown_by_provider", provider, normalized)
        self._increment_breakdown("breakdown_by_mode", mode, normalized)
        self._increment_breakdown("breakdown_by_task", task, normalized)

    def record_skill_promotion(self) -> None:
        self._metrics["skills_promoted"] += 1

    def record_policy_denial(self) -> None:
        self._metrics["policy_denials"] += 1

    def get(self) -> dict[str, Any]:
        metrics = self._metrics.copy()
        metrics["breakdown_by_provider"] = dict(self._metrics.get("breakdown_by_provider", {}))
        metrics["breakdown_by_mode"] = dict(self._metrics.get("breakdown_by_mode", {}))
        metrics["breakdown_by_task"] = dict(self._metrics.get("breakdown_by_task", {}))
        return metrics

    def insights(self, period: str = "all", top_n: int = 5) -> dict[str, Any]:
        """Return cost insight summary for all runs or a recent period."""
        runs = self._filter_runs(period)
        total_runs = len(runs)
        tokens_in = sum(r["tokens_in"] for r in runs)
        tokens_out = sum(r["tokens_out"] for r in runs)
        tokens_saved = sum(r["tokens_saved"] for r in runs)
        cost_usd = sum(r["cost_usd"] for r in runs)
        cost_saved_usd = sum(r["cost_saved_usd"] for r in runs)
        total_tokens = tokens_in + tokens_out
        gross_cost = cost_usd + cost_saved_usd
        total_possible_tokens = total_tokens + tokens_saved

        return {
            "period": period,
            "savings_summary": {
                "total_runs": total_runs,
                "tokens_input_total": tokens_in,
                "tokens_output_total": tokens_out,
                "tokens_saved_total": tokens_saved,
                "cost_usd_total": round(cost_usd, 6),
                "cost_saved_usd_total": round(cost_saved_usd, 6),
                "gross_cost_without_savings_usd": round(gross_cost, 6),
                "savings_rate": round(cost_saved_usd / gross_cost, 6) if gross_cost > 0 else 0.0,
            },
            "breakdown_by_provider": self._breakdown(runs, "provider"),
            "breakdown_by_mode": self._breakdown(runs, "mode"),
            "top_tasks": self._top_tasks(runs, top_n=top_n),
            "efficiency_metrics": {
                "avg_cost_per_run_usd": round(cost_usd / total_runs, 6) if total_runs else 0.0,
                "avg_tokens_per_run": round(total_tokens / total_runs, 2) if total_runs else 0.0,
                "cost_per_1k_tokens_usd": round(cost_usd / (total_tokens / 1000), 6) if total_tokens else 0.0,
                "token_savings_rate": round(tokens_saved / total_possible_tokens, 6) if total_possible_tokens > 0 else 0.0,
                "successful_runs": sum(1 for r in runs if r["status"] in ("completed", "partial")),
                "failed_runs": sum(1 for r in runs if r["status"] == "failed"),
                "blocked_runs": sum(1 for r in runs if r["status"] == "blocked"),
                "delta_reuse_total": sum(r["delta_reuse"] for r in runs),
                "avg_latency_ms": round(sum(r["latency_ms"] for r in runs) / total_runs, 2) if total_runs else 0.0,
            },
        }

    def reset(self) -> None:
        for k in self._metrics:
            if isinstance(self._metrics[k], int):
                self._metrics[k] = 0
            elif isinstance(self._metrics[k], float):
                self._metrics[k] = 0.0
            elif isinstance(self._metrics[k], dict):
                self._metrics[k] = {}
        self._runs.clear()

    def _increment_breakdown(self, name: str, key: str, run: dict[str, Any]) -> None:
        bucket = self._metrics.setdefault(name, {})
        entry = bucket.setdefault(
            key,
            {"runs": 0, "tokens": 0, "tokens_saved": 0, "cost_usd": 0.0, "cost_saved_usd": 0.0},
        )
        entry["runs"] += 1
        entry["tokens"] += run["tokens_in"] + run["tokens_out"]
        entry["tokens_saved"] += run["tokens_saved"]
        entry["cost_usd"] += run["cost_usd"]
        entry["cost_saved_usd"] += run["cost_saved_usd"]

    def _filter_runs(self, period: str) -> list[dict[str, Any]]:
        if period == "all":
            return list(self._runs)
        windows = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
        if period not in windows:
            period = "all"
        if period == "all":
            return list(self._runs)
        cutoff = datetime.now(timezone.utc) - windows[period]
        return [r for r in self._runs if r["timestamp"] >= cutoff]

    def _breakdown(self, runs: list[dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
        grouped: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"runs": 0, "tokens": 0, "tokens_saved": 0, "cost_usd": 0.0, "cost_saved_usd": 0.0}
        )
        for run in runs:
            key = str(run.get(field) or "unknown")
            grouped[key]["runs"] += 1
            grouped[key]["tokens"] += run["tokens_in"] + run["tokens_out"]
            grouped[key]["tokens_saved"] += run["tokens_saved"]
            grouped[key]["cost_usd"] += run["cost_usd"]
            grouped[key]["cost_saved_usd"] += run["cost_saved_usd"]
        return {k: self._rounded(v) for k, v in sorted(grouped.items())}

    def _top_tasks(self, runs: list[dict[str, Any]], top_n: int) -> list[dict[str, Any]]:
        grouped = self._breakdown(runs, "task")
        rows = [{"task": task, **values} for task, values in grouped.items()]
        rows.sort(key=lambda r: (r["cost_saved_usd"], r["tokens_saved"], r["runs"]), reverse=True)
        return rows[:top_n]

    def _rounded(self, values: dict[str, Any]) -> dict[str, Any]:
        return {
            "runs": int(values.get("runs", 0)),
            "tokens": int(values.get("tokens", 0)),
            "tokens_saved": int(values.get("tokens_saved", 0)),
            "cost_usd": round(float(values.get("cost_usd", 0.0)), 6),
            "cost_saved_usd": round(float(values.get("cost_saved_usd", 0.0)), 6),
        }
