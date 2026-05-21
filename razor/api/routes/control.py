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


@router.get("/skills/gallery")
def get_skills_gallery(
    sort: str = "stability_score",
    order: str = "desc",
    status: str | None = None,
    tag: str | None = None,
    author: str | None = None,
    min_rating: float | None = None,
    _: None = Depends(require_token),
) -> dict[str, Any]:
    """Return enriched skill gallery with sort/filter."""
    items = engine.skill_registry.list_all(status=status)
    filtered = []
    for sk in items:
        if tag and tag not in sk.get("tags", []):
            continue
        if author and sk.get("author") != author:
            continue
        if min_rating is not None and (sk.get("rating", 0.0) or 0.0) < min_rating:
            continue
        filtered.append(sk)
    reverse = order == "desc"
    key = sort if sort in {
        "stability_score", "success_count", "failure_count", "usage_count",
        "rating", "created_at", "last_used", "total_saved_tokens", "total_saved_cost_usd",
    } else "stability_score"
    def _sort_val(sk: dict[str, Any]):
        v = sk.get(key)
        if isinstance(v, (int, float)):
            return v
        return v or ("" if not reverse else "~~~")
    filtered.sort(key=_sort_val, reverse=reverse)
    return {"count": len(filtered), "items": filtered}


@router.get("/providers")
def get_providers(_: None = Depends(require_token)) -> dict[str, Any]:
    """Return registered provider catalog with ranking signals."""
    registry = engine.provider_registry
    providers = registry.list()
    items = []
    for p in providers:
        items.append({
            "name": p.name,
            "kind": p.kind,
            "model": p.model,
            "available": p.is_available(),
            "free": p.is_free,
            "cost_per_1k_tokens_usd": p.cost_per_1k_tokens_usd,
            "intelligence_score": p.intelligence_score,
            "avg_latency_ms": p.avg_latency_ms,
            "supports_tools": p.supports_tools,
            "priority": p.priority,
        })
    available = [i for i in items if i["available"]]
    return {
        "total": len(items),
        "available": len(available),
        "items": items,
    }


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


@router.get("/insights")
def get_insights(period: str = "all", _: None = Depends(require_token)) -> dict[str, Any]:
    """Return cost insight summary and breakdowns."""
    if period not in {"all", "24h", "7d", "30d"}:
        raise HTTPException(status_code=400, detail="period must be one of: all, 24h, 7d, 30d")
    return engine.telemetry.insights(period=period)


@router.get("/insights/recommendations")
def get_recommendations(period: str = "all", _: None = Depends(require_token)) -> dict[str, Any]:
    """Return cost-saving recommendations only."""
    if period not in {"all", "24h", "7d", "30d"}:
        raise HTTPException(status_code=400, detail="period must be one of: all, 24h, 7d, 30d")
    data = engine.telemetry.insights(period=period)
    return {"period": period, "recommendations": data.get("recommendations", [])}


@router.get("/savings")
def get_savings(_: None = Depends(require_token)) -> dict[str, Any]:
    """Return aggregated RazorCut / RazorDelta / Telemetry savings."""
    metrics = engine.telemetry.get()
    return {
        "total_runs": metrics.get("tasks_total", 0),
        "tokens": {
            "input_total": metrics.get("tokens_input_total", 0),
            "output_total": metrics.get("tokens_output_total", 0),
            "saved_total": metrics.get("tokens_saved_total", 0),
        },
        "cost": {
            "usd_total": round(metrics.get("cost_usd_total", 0.0), 4),
            "saved_usd_total": round(metrics.get("cost_saved_usd_total", 0.0), 4),
        },
        "razordelta": {
            "reused_traces_total": metrics.get("delta_reuse_total", 0),
        },
        "by_mode": {
            "procedural": metrics.get("tasks_procedural", 0),
            "hybrid": metrics.get("tasks_hybrid", 0),
            "agentic": metrics.get("tasks_agentic", 0),
        },
        "policy_denials": metrics.get("policy_denials", 0),
        "skills_promoted": metrics.get("skills_promoted", 0),
    }
