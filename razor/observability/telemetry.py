"""Telemetry and metrics collection (thread-safe)."""

from __future__ import annotations

import threading
from typing import Any


class Telemetry:
    """In-memory telemetry collector (can export to Prometheus/etc).

    Thread-safe: all read/write operations are guarded by ``threading.Lock``.
    Safe for concurrent invocation from parallel ``ExecutionEngine.run`` calls.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._metrics: dict[str, Any] = {
            "tasks_total": 0,
            "tasks_procedural": 0,
            "tasks_hybrid": 0,
            "tasks_agentic": 0,
            "tasks_compose": 0,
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
        with self._lock:
            self._metrics["tasks_total"] += 1
            key = f"tasks_{mode}"
            # Defensive: register unknown modes on the fly so we never KeyError under load
            if key not in self._metrics:
                self._metrics[key] = 0
            self._metrics[key] += 1
            self._metrics["tokens_input_total"] += tokens_in
            self._metrics["tokens_output_total"] += tokens_out
            self._metrics["cost_usd_total"] += cost_usd
            self._metrics["tokens_saved_total"] += tokens_saved
            self._metrics["cost_saved_usd_total"] += cost_saved_usd
            self._metrics["delta_reuse_total"] += delta_reuse

    def record_skill_promotion(self) -> None:
        with self._lock:
            self._metrics["skills_promoted"] += 1

    def record_policy_denial(self) -> None:
        with self._lock:
            self._metrics["policy_denials"] += 1

    def get(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._metrics)

    def reset(self) -> None:
        with self._lock:
            for k in list(self._metrics.keys()):
                if isinstance(self._metrics[k], int):
                    self._metrics[k] = 0
                elif isinstance(self._metrics[k], float):
                    self._metrics[k] = 0.0
