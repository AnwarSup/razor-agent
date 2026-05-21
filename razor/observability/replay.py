"""RazorReplay — inspect and replay trace timelines."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class ReplayStep:
    component: str
    event: str
    status: str | None
    metadata: dict[str, Any]


class RazorReplay:
    """Replay support over tracer timelines."""

    def __init__(self, tracer):
        self.tracer = tracer

    def timeline(self, trace_id: str) -> list[ReplayStep]:
        events = self.tracer.get_trace(trace_id)
        steps: list[ReplayStep] = []
        for event in events:
            metadata = event.get("metadata") or "{}"
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except json.JSONDecodeError:
                    metadata = {"raw": metadata}
            steps.append(
                ReplayStep(
                    component=event.get("component") or "unknown",
                    event=event.get("event") or "unknown",
                    status=event.get("status"),
                    metadata=metadata,
                )
            )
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
