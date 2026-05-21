"""Guard decision routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from razor.api.auth import require_token
from razor.api.deps import state_db

router = APIRouter(prefix="/guard", tags=["guard"])


def _record_guard_decision(task_id: str, decision: str, tenant_id: str = "system") -> dict[str, Any]:
    ts = datetime.now(timezone.utc).isoformat()
    with state_db.write() as conn:
        conn.execute(
            "INSERT INTO guard_decisions(tenant_id, task_id, decision, actor, timestamp) VALUES (?, ?, ?, ?, ?)",
            (tenant_id, task_id, decision, "operator", ts),
        )
    return {"tenant_id": tenant_id, "task_id": task_id, "decision": decision, "status": "recorded", "timestamp": ts}


@router.post("/approve/{task_id}")
def approve_task(task_id: str, _: None = Depends(require_token)) -> dict[str, Any]:
    return _record_guard_decision(task_id, "approve")


@router.post("/deny/{task_id}")
def deny_task(task_id: str, _: None = Depends(require_token)) -> dict[str, Any]:
    return _record_guard_decision(task_id, "deny")


@router.get("/{task_id}")
def guard_history(task_id: str, tenant_id: str | None = None, _: None = Depends(require_token)) -> dict[str, Any]:
    with state_db.read() as conn:
        if tenant_id:
            rows = conn.execute(
                "SELECT tenant_id, task_id, decision, actor, timestamp, metadata FROM guard_decisions WHERE task_id=? AND tenant_id=? ORDER BY id DESC",
                (task_id, tenant_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT tenant_id, task_id, decision, actor, timestamp, metadata FROM guard_decisions WHERE task_id=? ORDER BY id DESC",
                (task_id,),
            ).fetchall()
    return {"count": len(rows), "items": [dict(r) for r in rows]}
