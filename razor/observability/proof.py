"""RazorProof — auditable execution proof builder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ProofBundle:
    trace_id: str
    task_id: str
    provider: str | None
    model: str | None
    verification_status: str
    summary: str
    evidence: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "task_id": self.task_id,
            "provider": self.provider,
            "model": self.model,
            "verification_status": self.verification_status,
            "summary": self.summary,
            "evidence": self.evidence,
        }


class RazorProof:
    """Build a portable proof object from plan/result/trace metadata."""

    def build(self, envelope, plan, result, route, delta=None) -> ProofBundle:
        evidence = {
            "route_reason": getattr(route, "reason", ""),
            "fallback_used": getattr(route, "is_fallback", False),
            "policy": result.policy_decision or {},
            "verification": result.verification,
            "token_usage": result.token_usage,
            "cost_usd": result.cost_estimate_usd,
            "latency_ms": result.latency_ms,
            "attempts": result.attempts,
            "razorcut": result.razorcut_report,
            "delta": delta or {},
            "selected_mode": plan.mode,
            "selected_model": plan.selected_model,
        }
        summary = (
            f"provider={result.provider_used} model={result.model_used} "
            f"verify={result.verification.get('status')} cost=${result.cost_estimate_usd:.4f}"
        )
        return ProofBundle(
            trace_id=envelope.trace_id,
            task_id=envelope.task_id,
            provider=result.provider_used,
            model=result.model_used,
            verification_status=result.verification.get("status", "unknown"),
            summary=summary,
            evidence=evidence,
        )
