"""Stripe billing integration stub."""

from __future__ import annotations

import os
from typing import Any


class StripeBillingStub:
    """Stub for Stripe checkout + webhook handling."""

    def __init__(self, secret_key: str | None = None):
        self.secret_key = secret_key or os.environ.get("STRIPE_SECRET_KEY", "")

    def create_checkout_session(self, tenant_id: str, amount_usd: float) -> dict[str, Any]:
        return {
            "tenant_id": tenant_id,
            "amount_usd": amount_usd,
            "checkout_url": f"https://checkout.stripe.com/stub/{tenant_id}/{int(amount_usd * 100)}",
            "session_id": f"cs_stub_{tenant_id}_{int(amount_usd * 100)}",
            "live": bool(self.secret_key),
        }

    def handle_webhook(self, event: dict[str, Any]) -> dict[str, Any]:
        event_type = event.get("type", "")
        if event_type == "checkout.session.completed":
            return {
                "action": "top_up",
                "tenant_id": event.get("metadata", {}).get("tenant_id"),
                "amount_usd": (event.get("amount_total", 0) or 0) / 100,
            }
        return {"action": "ignore"}
