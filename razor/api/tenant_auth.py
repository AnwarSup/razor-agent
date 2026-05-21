"""Tenant authentication middleware for FastAPI."""

from __future__ import annotations

from fastapi import Header, HTTPException, Request

from razor.tenancy.models import TenantStore


_tenant_store: TenantStore | None = None


def get_tenant_store() -> TenantStore:
    global _tenant_store
    if _tenant_store is None:
        _tenant_store = TenantStore()
    return _tenant_store


def require_tenant(
    request: Request,
    x_razor_key: str | None = Header(default=None),
) -> dict:
    if not x_razor_key:
        raise HTTPException(status_code=401, detail="missing X-Razor-Key header")
    store = get_tenant_store()
    tenant = store.authenticate(x_razor_key)
    if not tenant:
        raise HTTPException(status_code=403, detail="invalid or revoked API key")
    if tenant.get("quota_tokens", 0) <= 0 and tenant.get("balance_usd", 0) <= 0:
        raise HTTPException(status_code=402, detail="quota exhausted — top up required")
    request.state.tenant = tenant
    return tenant
