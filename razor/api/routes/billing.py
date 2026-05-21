"""Billing routes (Stripe stub)."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends
from razor.api.auth import require_token
from razor.api.deps import billing, tenants

router = APIRouter(prefix="/billing", tags=["billing"])


@router.post("/checkout/{tenant_id}")
def billing_checkout(tenant_id: str, amount_usd: float, _: None = Depends(require_token)) -> dict[str, Any]:
    return billing.create_checkout_session(tenant_id, amount_usd)


@router.post("/stripe/webhook")
def stripe_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    result = billing.handle_webhook(payload)
    if result.get("action") == "top_up":
        tid = result.get("tenant_id")
        amt = result.get("amount_usd", 0)
        if tid:
            tenants.top_up(tid, amt)
    return result
