"""RazorDelta — task delta extraction and reuse hints."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any


@dataclass
class DeltaResult:
    similarity: float
    changed_tokens_estimate: int
    reusable_tokens_estimate: int
    reused_trace_ids: list[str] = field(default_factory=list)
    delta_summary: str = ""


class RazorDelta:
    """Detect task-level deltas against recent successful traces."""

    def __init__(self, episodic_store):
        self.episodic = episodic_store

    def compare(self, user_input: str, limit: int = 3) -> DeltaResult:
        traces = self.episodic.find_similar(user_input, limit=limit)
        if not traces:
            raw_tokens = max(1, len(user_input.split()) * 2)
            return DeltaResult(
                similarity=0.0,
                changed_tokens_estimate=raw_tokens,
                reusable_tokens_estimate=0,
                delta_summary="No prior trace found",
            )

        best = traces[0]
        similarity = self._similarity(user_input, best.get("user_input", ""))
        raw_tokens = max(1, len(user_input.split()) * 2)
        reusable = int(raw_tokens * similarity)
        changed = max(1, raw_tokens - reusable)
        summary = self._summary(user_input, best, similarity)
        return DeltaResult(
            similarity=similarity,
            changed_tokens_estimate=changed,
            reusable_tokens_estimate=reusable,
            reused_trace_ids=[t["trace_id"] for t in traces],
            delta_summary=summary,
        )

    def _similarity(self, a: str, b: str) -> float:
        return SequenceMatcher(None, a.lower(), b.lower()).ratio()

    def _summary(self, current: str, trace: dict[str, Any], similarity: float) -> str:
        baseline = trace.get("user_input", "")
        return (
            f"similarity={similarity:.2f}; baseline='{baseline[:80]}'; "
            f"current='{current[:80]}'; result={trace.get('result_status')}"
        )
