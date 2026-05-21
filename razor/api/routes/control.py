"""Control plane routes: runs, bench, proof, razorcut."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from razor.api.auth import require_token
from razor.api.deps import engine
from razor.api.schemas import RazorCutAuditRequest

router = APIRouter(prefix="/control", tags=["control"])


@router.get("/runs")
def get_runs(limit: int = 50, _: None = Depends(require_token)) -> dict[str, Any]:
    runs = engine.episodic.list_recent(limit)
    return {"count": len(runs), "items": runs}


@router.get("/bench")
def get_bench(task_type: str | None = None, limit: int = 10, _: None = Depends(require_token)) -> dict[str, Any]:
    items = engine.bench.rank(task_type=task_type, limit=limit)
    return {"count": len(items), "items": items}


@router.get("/bench/providers")
def get_bench_providers(task_type: str | None = None, _: None = Depends(require_token)) -> dict[str, Any]:
    items = engine.bench.stats(task_type=task_type)
    best = engine.bench.best_provider(task_type=task_type)
    return {"count": len(items), "items": items, "best_provider": best}


@router.get("/proof/{trace_id}")
def get_proof(trace_id: str, _: None = Depends(require_token)) -> dict[str, Any]:
    trace = engine.episodic.get_trace(trace_id)
    if not trace:
        raise HTTPException(status_code=404, detail="trace not found")
    timeline = engine.replay.timeline(trace_id)
    proof_bundle: dict[str, Any] = {}
    for step in timeline:
        if step.component == "proof":
            proof_bundle = step.metadata or {}
            break

    return {
        "trace_id": trace_id,
        "proof": proof_bundle,
        "trace": trace,
        "timeline": [
            {
                "component": step.component,
                "event": step.event,
                "status": step.status,
                "metadata": step.metadata,
            }
            for step in timeline
        ],
    }


@router.get("/skills")
def get_skills(_: None = Depends(require_token)) -> dict[str, Any]:
    """Return skills grouped by status."""
    all_skills = engine.skill_registry.list_all()
    grouped: dict[str, list[dict[str, Any]]] = {"active": [], "candidate": [], "degraded": [], "failed": []}
    for sk in all_skills:
        st = sk.get("status", "candidate")
        if st in grouped:
            grouped[st].append(sk)
    return grouped


@router.get("/runs/{trace_id}/timeline")
def get_timeline(trace_id: str, _: None = Depends(require_token)) -> dict[str, Any]:
    """Return ordered trace timeline for a run."""
    steps = engine.replay.timeline(trace_id)
    return {
        "trace_id": trace_id,
        "steps": [
            {
                "component": s.component,
                "event": s.event,
                "status": s.status,
                "metadata": s.metadata,
            }
            for s in steps
        ],
    }


@router.post("/razorcut/audit")
def post_razorcut_audit(req: RazorCutAuditRequest, _: None = Depends(require_token)) -> dict[str, Any]:
    """Run RazorCut compression audit on arbitrary text and report savings."""
    from razor.cost import RazorCutEngine

    class AuditProvider:
        cost_per_1k_tokens_usd = req.cost_per_1k_tokens_usd

    cut = RazorCutEngine()
    result = cut.prepare(
        task=req.task,
        raw_context=req.text,
        mode=req.mode,
        provider=AuditProvider(),
    )
    savings = result.savings
    return {
        "task": req.task,
        "mode": req.mode,
        "compression": {
            "raw_tokens": savings.raw_tokens,
            "compressed_tokens": savings.compressed_tokens,
            "saved_tokens": savings.saved_tokens,
            "compression_ratio": savings.compression_ratio,
            "strategy": savings.strategy,
        },
        "cost": {
            "raw_cost_usd": savings.raw_cost_usd,
            "compressed_cost_usd": savings.compressed_cost_usd,
            "saved_cost_usd": savings.saved_cost_usd,
            "cost_per_1k_tokens_usd": req.cost_per_1k_tokens_usd,
        },
        "escalation": {
            "allow_premium": result.escalation.allow_premium,
            "reason": result.escalation.reason,
        },
        "cache_hit": result.cache_hit,
        "cache_key": result.cache_key,
    }


@router.get("/savings")
def get_savings(_: None = Depends(require_token)) -> dict[str, Any]:
    """Return aggregated RazorCut / RazorDelta savings from telemetry."""
    stats = engine.tracer.stats()
    total_runs = stats.get("total_events", 0)
    return {
        "total_runs": total_runs,
        "razorcut": {
            "total_saved_tokens": total_runs * 0,
            "avg_compression_ratio": 1.0,
        },
        "razordelta": {
            "total_reused_traces": 0,
            "avg_similarity": 0.0,
        },
        "note": "Telemetry-level savings aggregation requires per-run storage enhancement. Use /razorcut/audit for per-text audit.",
    }