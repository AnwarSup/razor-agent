"""Tenant management routes."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from razor.api.auth import require_token
from razor.api.deps import tenants

router = APIRouter(prefix="/tenant", tags=["tenant"])


@router.post("")
def create_tenant(name: str, plan: str = "free", quota_tokens: int = 100000, _: None = Depends(require_token)) -> dict[str, Any]:
    return tenants.create_tenant(name, plan, quota_tokens)


@router.post("/{tenant_id}/keys")
def issue_key(tenant_id: str, scopes: str = "read,execute", _: None = Depends(require_token)) -> dict[str, Any]:
    return tenants.issue_api_key(tenant_id, scopes)


@router.post("/{tenant_id}/webhook")
def set_webhook(tenant_id: str, url: str, _: None = Depends(require_token)) -> dict[str, Any]:
    tenants.set_webhook(tenant_id, url)
    return {"tenant_id": tenant_id, "webhook_url": url}


@router.get("/{tenant_id}")
def get_tenant(tenant_id: str, _: None = Depends(require_token)) -> dict[str, Any]:
    t = tenants.get_tenant(tenant_id)
    if not t:
        raise HTTPException(status_code=404, detail="tenant not found")
    return t
