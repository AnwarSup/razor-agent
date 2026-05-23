"""RazorReplay — full execution replay from proof bundles.

Enhanced replay system that can:
- Reconstruct full execution timeline from trace events
- Export replay as JSON bundle for debugging
- Diff two replays for regression analysis
- Step-through replay with state at each stage

Zero external deps — pure Python.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ReplayStep:
    component: str
    event: str
    status: str | None
    metadata: dict[str, Any]
    timestamp: float | None = None
    latency_ms: float = 0
    token_in: int = 0
    token_out: int = 0
    cost_usd: float = 0


@dataclass
class ReplayBundle:
    """Complete replay bundle for debugging/export."""
    trace_id: str
    task_id: str
    user_input: str
    steps: list[ReplayStep]
    total_latency_ms: float
    total_cost_usd: float
    total_tokens: int
    status: str
    exported_at: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "task_id": self.task_id,
            "user_input": self.user_input,
            "steps": [
                {
                    "component": s.component, "event": s.event, "status": s.status,
                    "metadata": s.metadata, "timestamp": s.timestamp,
                    "latency_ms": s.latency_ms, "token_in": s.token_in,
                    "token_out": s.token_out, "cost_usd": s.cost_usd,
                }
                for s in self.steps
            ],
            "total_latency_ms": self.total_latency_ms,
            "total_cost_usd": self.total_cost_usd,
            "total_tokens": self.total_tokens,
            "status": self.status,
            "exported_at": self.exported_at,
            "metadata": self.metadata,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, default=str)

    def summary(self) -> dict[str, Any]:
        """Compact summary of the replay."""
        component_latencies: dict[str, float] = {}
        for s in self.steps:
            component_latencies[s.component] = component_latencies.get(s.component, 0) + s.latency_ms
        slowest = max(component_latencies.items(), key=lambda x: x[1]) if component_latencies else ("none", 0)
        return {
            "trace_id": self.trace_id,
            "total_steps": len(self.steps),
            "total_latency_ms": self.total_latency_ms,
            "total_cost_usd": self.total_cost_usd,
            "total_tokens": self.total_tokens,
            "status": self.status,
            "slowest_component": slowest[0],
            "slowest_latency_ms": slowest[1],
            "components": list(component_latencies.keys()),
        }


@dataclass
class ReplayDiff:
    """Diff between two replays for regression analysis."""
    trace_a: str
    trace_b: str
    latency_delta_ms: float
    cost_delta_usd: float
    token_delta: int
    status_changed: bool
    new_steps: list[str]
    removed_steps: list[str]
    changed_steps: list[dict[str, Any]]


class RazorReplay:
    """Enhanced replay system with export, diff, and step-through.

    Usage:
        replay = RazorReplay(tracer)
        timeline = replay.timeline(trace_id)
        bundle = replay.export_bundle(trace_id)
        diff = replay.diff_replays(trace_a_id, trace_b_id)
    """

    def __init__(self, tracer):
        self.tracer = tracer

    def timeline(self, trace_id: str) -> list[ReplayStep]:
        """Get ordered execution timeline for a trace."""
        events = self.tracer.get_trace(trace_id)
        steps: list[ReplayStep] = []
        for event in events:
            metadata = event.get("metadata") or "{}"
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except (json.JSONDecodeError, TypeError):
                    metadata = {"raw": metadata}
            steps.append(ReplayStep(
                component=event.get("component") or "unknown",
                event=event.get("event") or "unknown",
                status=event.get("status"),
                metadata=metadata,
                timestamp=event.get("timestamp"),
                latency_ms=event.get("latency_ms", 0) or 0,
                token_in=event.get("token_in", 0) or 0,
                token_out=event.get("token_out", 0) or 0,
            ))
        return steps

    def dry_run_summary(self, trace_id: str) -> dict[str, Any]:
        steps = self.timeline(trace_id)
        return {
            "trace_id": trace_id,
            "steps": len(steps),
            "components": [s.component for s in steps],
            "statuses": [s.status for s in steps],
            "replayable": bool(steps),
        }

    def export_bundle(self, trace_id: str, episodic_store=None, user_input: str = "") -> ReplayBundle:
        """Export a complete replay bundle for debugging."""
        steps = self.timeline(trace_id)
        total_latency = sum(s.latency_ms for s in steps)
        total_tokens = sum(s.token_in + s.token_out for s in steps)
        total_cost = sum(s.cost_usd for s in steps)

        # Try to get user_input from episodic store
        if not user_input and episodic_store:
            try:
                trace = episodic_store.get_trace(trace_id)
                if trace:
                    user_input = trace.get("user_input", "")
            except Exception:
                pass

        # Determine final status from last step
        final_status = "unknown"
        if steps:
            final_status = steps[-1].status or "unknown"

        return ReplayBundle(
            trace_id=trace_id,
            task_id=steps[0].metadata.get("task_id", "") if steps else "",
            user_input=user_input,
            steps=steps,
            total_latency_ms=round(total_latency, 2),
            total_cost_usd=round(total_cost, 6),
            total_tokens=total_tokens,
            status=final_status,
            exported_at=time.time(),
        )

    def diff_replays(self, trace_a: str, trace_b: str) -> ReplayDiff:
        """Diff two replays for regression analysis."""
        steps_a = self.timeline(trace_a)
        steps_b = self.timeline(trace_b)

        components_a = {s.component for s in steps_a}
        components_b = {s.component for s in steps_b}

        new_steps = list(components_b - components_a)
        removed_steps = list(components_a - components_b)

        changed: list[dict[str, Any]] = []
        for comp in components_a & components_b:
            a_latency = sum(s.latency_ms for s in steps_a if s.component == comp)
            b_latency = sum(s.latency_ms for s in steps_b if s.component == comp)
            if abs(a_latency - b_latency) > 10:  # >10ms difference
                changed.append({
                    "component": comp,
                    "latency_a_ms": a_latency,
                    "latency_b_ms": b_latency,
                    "delta_ms": b_latency - a_latency,
                })

        total_a = sum(s.latency_ms for s in steps_a)
        total_b = sum(s.latency_ms for s in steps_b)
        cost_a = sum(s.cost_usd for s in steps_a)
        cost_b = sum(s.cost_usd for s in steps_b)
        tokens_a = sum(s.token_in + s.token_out for s in steps_a)
        tokens_b = sum(s.token_in + s.token_out for s in steps_b)

        return ReplayDiff(
            trace_a=trace_a,
            trace_b=trace_b,
            latency_delta_ms=round(total_b - total_a, 2),
            cost_delta_usd=round(cost_b - cost_a, 6),
            token_delta=tokens_b - tokens_a,
            status_changed=(steps_a[-1].status if steps_a else None) != (steps_b[-1].status if steps_b else None),
            new_steps=new_steps,
            removed_steps=removed_steps,
            changed_steps=changed,
        )

    def step_through(self, trace_id: str) -> list[dict[str, Any]]:
        """Step-through replay — returns state at each stage."""
        steps = self.timeline(trace_id)
        state_history: list[dict[str, Any]] = []
        cumulative_latency = 0.0
        cumulative_tokens = 0

        for i, step in enumerate(steps):
            cumulative_latency += step.latency_ms
            cumulative_tokens += step.token_in + step.token_out
            state_history.append({
                "step": i + 1,
                "component": step.component,
                "event": step.event,
                "status": step.status,
                "cumulative_latency_ms": round(cumulative_latency, 2),
                "cumulative_tokens": cumulative_tokens,
                "step_latency_ms": step.latency_ms,
                "metadata": step.metadata,
            })

        return state_history
