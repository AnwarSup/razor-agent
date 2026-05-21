"""Webhook dispatcher — async-safe HTTP POST with HMAC and retry."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx


def sign_payload(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class WebhookDispatcher:
    def __init__(self, max_retries: int = 3, base_delay: float = 1.0, timeout_s: int = 10):
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.timeout_s = timeout_s

    def dispatch(self, url: str, secret: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps({"event": event, "payload": payload}, default=str).encode()
        sig = sign_payload(secret, body)
        headers = {
            "Content-Type": "application/json",
            "X-Razor-Event": event,
            "X-Razor-Signature": f"sha256={sig}",
        }
        attempts: list[dict[str, Any]] = []
        for i in range(self.max_retries):
            try:
                r = httpx.post(url, content=body, headers=headers, timeout=self.timeout_s)
                attempts.append({"attempt": i + 1, "status": r.status_code})
                if 200 <= r.status_code < 300:
                    return {"delivered": True, "attempts": attempts}
            except Exception as e:
                attempts.append({"attempt": i + 1, "error": str(e)})
            time.sleep(self.base_delay * (2 ** i))
        return {"delivered": False, "attempts": attempts}
