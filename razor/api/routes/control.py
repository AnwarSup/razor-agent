"""Control plane routes: runs, bench, proof, timeline, skills."""

from __future__ import annotations

import json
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


@router.get("/proof/{trace_id}")
def get_proof(trace_id: str, _: None = Depends(require_token)) -> dict[str, Any]:
    trace = engine.episodic.get_trace(trace_id)
    if not trace:
        raise HTTPException(status_code=404, detail="trace not found")
    return {"trace_id": trace_id, "proof": trace.get("metadata", {}) or {}, "trace": trace}


@router.get("/runs/{trace_id}/timeline")
def get_timeline(trace_id: str, _: None = Depends(require_token)) -> dict[str, Any]:
    """Return ordered execution timeline for a trace.

    Each event includes: component, event type, status, timestamp, and metadata.
    """
    events = engine.tracer.get_trace(trace_id)
    if not events:
        raise HTTPException(status_code=404, detail="trace not found")
    # Parse metadata JSON strings
    cleaned = []
    for ev in events:
        meta = ev.get("metadata")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except (json.JSONDecodeError, TypeError):
                meta = {}
        cleaned.append({
            "event_id": ev.get("event_id"),
            "component": ev.get("component"),
            "event": ev.get("event"),
            "status": ev.get("status"),
            "mode": ev.get("mode"),
            "latency_ms": ev.get("latency_ms", 0),
            "token_in": ev.get("token_in", 0),
            "token_out": ev.get("token_out", 0),
            "timestamp": ev.get("timestamp"),
            "metadata": meta or {},
        })
    return {"trace_id": trace_id, "steps": len(cleaned), "events": cleaned}


@router.get("/skills")
def get_skills(_: None = Depends(require_token)) -> dict[str, Any]:
    """Return skill gallery grouped by status.

    Groups: active, degraded, candidate, failed, inactive.
    Each skill includes: skill_id, title, status, stability_score,
    success_count, failure_count, last_used, total_uses.
    """
    import sqlite3
    from pathlib import Path

    db_path = Path("~/.config/razor/procedural.db").expanduser()
    if not db_path.exists():
        return {"total": 0, "by_status": {}}

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT skill_id, title, status, stability_score, "
            "success_count, failure_count, last_used, total_uses "
            "FROM skills ORDER BY status, stability_score DESC"
        ).fetchall()

    by_status: dict[str, list[dict]] = {}
    for r in rows:
        entry = {
            "skill_id": r["skill_id"],
            "title": r["title"] or "",
            "status": r["status"],
            "stability_score": r["stability_score"] or 0.0,
            "success_count": r["success_count"] or 0,
            "failure_count": r["failure_count"] or 0,
            "last_used": r["last_used"] or "",
            "total_uses": r["total_uses"] or 0,
        }
        status = r["status"] or "unknown"
        by_status.setdefault(status, []).append(entry)

    return {"total": len(rows), "by_status": by_status}
