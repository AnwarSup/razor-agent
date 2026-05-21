"""Control plane routes: runs, bench, proof."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from razor.api.auth import require_token
from razor.api.deps import engine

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
    return {"trace_id": trace_id, "proof": trace.get("metadata", {}) or {}, "trace": trace}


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
