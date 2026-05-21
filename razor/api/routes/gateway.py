"""Gateway execution route (tenant-scoped)."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends
from razor.api.deps import engine, tenants
from razor.api.schemas import GatewayRunRequest
from razor.api.tenant_auth import require_tenant
from razor.webhooks.dispatcher import WebhookDispatcher

router = APIRouter(prefix="/gateway", tags=["gateway"])


@router.post("/run")
def gateway_run(payload: GatewayRunRequest, tenant: dict = Depends(require_tenant)) -> dict[str, Any]:
    from razor.runtime.planner import TaskEnvelope
    envelope = TaskEnvelope(user_input=payload.user_input, constraints=payload.constraints, metadata={"tenant_id": tenant["tenant_id"], **payload.metadata})
    engine.skill_registry.for_tenant(tenant["tenant_id"])
    result = engine.run(envelope)
    total_tokens = (result.token_usage or {}).get("input", 0) + (result.token_usage or {}).get("output", 0)
    tenants.deduct_usage(tenant["tenant_id"], total_tokens, result.cost_estimate_usd or 0)
    if tenant.get("webhook_url") and tenant.get("webhook_secret"):
        dispatcher = WebhookDispatcher()
        dispatcher.dispatch(
            url=tenant["webhook_url"],
            secret=tenant["webhook_secret"],
            event="task.completed" if result.status in ("completed", "partial") else "task.failed",
            payload={
                "task_id": result.task_id,
                "trace_id": result.trace_id,
                "status": result.status,
                "summary": result.summary,
                "provider_used": result.provider_used,
                "model_used": result.model_used,
                "token_usage": result.token_usage,
                "cost_usd": result.cost_estimate_usd,
                "latency_ms": result.latency_ms,
                "verification": result.verification,
                "proof_bundle": result.proof_bundle,
            },
        )
    return result.__dict__
