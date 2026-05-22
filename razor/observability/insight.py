"""RazorInsight — analytics over traces, bench, telemetry, and cache."""

from __future__ import annotations

from typing import Any


class RazorInsight:
    """Builds human-readable cost/performance analytics snapshots."""

    def __init__(self, tracer, telemetry, bench=None, cache=None):
        self.tracer = tracer
        self.telemetry = telemetry
        self.bench = bench
        self.cache = cache

    def snapshot(self, tenant_id: str = "system") -> dict[str, Any]:
        metrics = self.telemetry.get()
        trace_stats = self.tracer.stats(tenant_id=tenant_id)
        cache_stats = self.cache.stats(tenant_id=tenant_id) if self.cache else {
            "entries": 0,
            "total_hits": 0,
            "saved_usd": 0.0,
            "saved_tokens": 0,
        }

        total_tasks = max(1, metrics.get("tasks_total", 0))
        avg_cost = metrics.get("cost_usd_total", 0.0) / total_tasks
        avg_input = metrics.get("tokens_input_total", 0) / total_tasks
        avg_output = metrics.get("tokens_output_total", 0) / total_tasks

        by_mode = {
            "procedural": metrics.get("tasks_procedural", 0),
            "hybrid": metrics.get("tasks_hybrid", 0),
            "agentic": metrics.get("tasks_agentic", 0),
        }

        top_provider = None
        if self.bench:
            ranked = self.bench.rank(task_type=None, limit=1)
            if ranked:
                top_provider = ranked[0].get("provider")

        return {
            "tenant_id": tenant_id,
            "tasks_total": metrics.get("tasks_total", 0),
            "cost_usd_total": round(metrics.get("cost_usd_total", 0.0), 6),
            "cost_saved_usd_total": round(
                metrics.get("cost_saved_usd_total", 0.0) + cache_stats.get("saved_usd", 0.0),
                6,
            ),
            "tokens_input_total": metrics.get("tokens_input_total", 0),
            "tokens_output_total": metrics.get("tokens_output_total", 0),
            "tokens_saved_total": metrics.get("tokens_saved_total", 0) + cache_stats.get("saved_tokens", 0),
            "avg_cost_per_task": round(avg_cost, 6),
            "avg_input_tokens": round(avg_input, 2),
            "avg_output_tokens": round(avg_output, 2),
            "cache": cache_stats,
            "trace_events": trace_stats.get("total_events", 0),
            "tasks_by_mode": by_mode,
            "events_by_status": trace_stats.get("by_status", {}),
            "top_provider": top_provider,
            "policy_denials": metrics.get("policy_denials", 0),
            "delta_reuse_total": metrics.get("delta_reuse_total", 0),
        }

    def render_text(self, tenant_id: str = "system") -> str:
        s = self.snapshot(tenant_id=tenant_id)
        return (
            "RazorInsight\n"
            f"tenant: {s['tenant_id']}\n"
            f"tasks: {s['tasks_total']}\n"
            f"cost total: ${s['cost_usd_total']}\n"
            f"cost saved: ${s['cost_saved_usd_total']}\n"
            f"avg/task: ${s['avg_cost_per_task']}\n"
            f"cache hits: {s['cache']['total_hits']}\n"
            f"cache saved: ${round(s['cache']['saved_usd'], 6)}\n"
            f"top provider: {s['top_provider'] or '-'}\n"
            f"modes: procedural={s['tasks_by_mode']['procedural']} hybrid={s['tasks_by_mode']['hybrid']} agentic={s['tasks_by_mode']['agentic']}"
        )
