"""Telemetry and metrics collection."""

from __future__ import annotations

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
        }

    def record_task(self, mode: str, tokens_in: int, tokens_out: int, cost_usd: float, tokens_saved: int = 0, cost_saved_usd: float = 0.0, delta_reuse: int = 0) -> None:
        self._metrics["tasks_total"] += 1
        self._metrics[f"tasks_{mode}"] += 1
        self._metrics["tokens_input_total"] += tokens_in
        self._metrics["tokens_output_total"] += tokens_out
        self._metrics["cost_usd_total"] += cost_usd
        self._metrics["tokens_saved_total"] += tokens_saved
        self._metrics["cost_saved_usd_total"] += cost_saved_usd
        self._metrics["delta_reuse_total"] += delta_reuse

    def record_skill_promotion(self) -> None:
        self._metrics["skills_promoted"] += 1

    def record_policy_denial(self) -> None:
        self._metrics["policy_denials"] += 1

    def get(self) -> dict[str, Any]:
        return self._metrics.copy()

    def reset(self) -> None:
        for k in self._metrics:
            if isinstance(self._metrics[k], int):
                self._metrics[k] = 0
            elif isinstance(self._metrics[k], float):
                self._metrics[k] = 0.0
