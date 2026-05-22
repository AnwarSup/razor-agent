"""Billing routes (Stripe stub)."""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from razor.api.auth import require_token
from razor.api.deps import billing, tenants

router = APIRouter(prefix="/billing", tags=["billing"])


@router.post("/checkout/{tenant_id}")
def billing_checkout(tenant_id: str, amount_usd: float, _: None = Depends(require_token)) -> dict[str, Any]:
    return billing.create_checkout_session(tenant_id, amount_usd)


@router.post("/stripe/webhook")
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
) -> dict[str, Any]:
    """Stripe webhook handler with signature verification.

    If STRIPE_WEBHOOK_SECRET is set, verifies the signature.
    Otherwise, accepts without verification (for dev/stub mode).
    """
    webhook_secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

    if webhook_secret and not stripe_signature:
        raise HTTPException(status_code=400, detail="Missing Stripe-Signature header")

    payload = await request.json()

    # Verify signature if secret is configured
    if webhook_secret and stripe_signature:
        body = await request.body()
        expected_sig = hmac.new(
            webhook_secret.encode(),
            body,
            hashlib.sha256,
        ).hexdigest()
        # Parse Stripe-Signature header: t=...,v1=...
        sig_parts = dict(p.split("=", 1) for p in stripe_signature.split(",") if "=" in p)
        actual_sig = sig_parts.get("v1", "")
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise HTTPException(status_code=403, detail="Invalid Stripe signature")

    result = billing.handle_webhook(payload)
    if result.get("action") == "top_up":
        tid = result.get("tenant_id")
        amt = result.get("amount_usd", 0)
        if tid:
            tenants.top_up(tid, amt)
    return result
