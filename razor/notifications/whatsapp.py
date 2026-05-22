"""WhatsApp notification adapter — Meta Cloud API / Twilio.

Two modes:
1. Meta Cloud API (default) — WHATSAPP_API_TOKEN + WHATSAPP_PHONE_NUMBER
2. Twilio — TWILIO_ACCOUNT_SID + TWILIO_AUTH_TOKEN + TWILIO_WHATSAPP_FROM

Env vars:
    WHATSAPP_API_TOKEN     — Meta Cloud API permanent token
    WHATSAPP_PHONE_NUMBER  — Sender phone number (e.g. 1234567890)
    WHATSAPP_API_VERSION   — API version (default: v22.0)
    WHATSAPP_API_BASE      — Custom API base URL (optional)
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from razor.notifications.base import BaseNotificationAdapter, NotificationResult


class WhatsAppAdapter(BaseNotificationAdapter):
    """Send messages to WhatsApp via Meta Cloud API."""

    platform = "whatsapp"

    @classmethod
    def _config(cls) -> dict[str, str]:
        token = os.getenv("WHATSAPP_API_TOKEN", "").strip()
        phone = os.getenv("WHATSAPP_PHONE_NUMBER", "").strip()
        version = os.getenv("WHATSAPP_API_VERSION", "v22.0").strip()
        base = os.getenv("WHATSAPP_API_BASE", f"https://graph.facebook.com/{version}").strip()
        return {"token": token, "phone": phone, "base": base}

    @classmethod
    def send(
        cls,
        message: str,
        *,
        target: str | None = None,
        to: str | None = None,
        **kwargs: Any,
    ) -> NotificationResult:
        cfg = cls._config()
        if not cfg["token"] or not cfg["phone"]:
            return NotificationResult(
                success=False,
                platform=cls.platform,
                detail="WHATSAPP_API_TOKEN and WHATSAPP_PHONE_NUMBER required",
            )

        recipient = target or to
        if not recipient:
            return NotificationResult(
                success=False,
                platform=cls.platform,
                detail="No recipient (to) provided",
            )

        url = f"{cfg['base']}/{cfg['phone']}/messages"
        headers = {
            "Authorization": f"Bearer {cfg['token']}",
            "Content-Type": "application/json",
        }
        payload = {
            "messaging_product": "whatsapp",
            "to": recipient,
            "type": "text",
            "text": {"preview_url": False, "body": message},
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, json=payload, headers=headers)
                data = resp.json()
        except Exception as exc:
            return NotificationResult(
                success=False,
                platform=cls.platform,
                detail=f"HTTP error: {exc}",
                raw={"exception": str(exc)},
            )

        if resp.status_code in (200, 201):
            return NotificationResult(
                success=True,
                platform=cls.platform,
                detail=f"Sent to WhatsApp {recipient}",
                raw=data,
            )

        error_info = data.get("error", {}).get("message", "Unknown API error")
        return NotificationResult(
            success=False,
            platform=cls.platform,
            detail=error_info,
            raw=data,
        )

    @classmethod
    def check_config(cls) -> tuple[bool, str]:
        cfg = cls._config()
        if cfg["token"] and cfg["phone"]:
            return True, "WHATSAPP_API_TOKEN + WHATSAPP_PHONE_NUMBER set"
        return False, "Missing WHATSAPP_API_TOKEN or WHATSAPP_PHONE_NUMBER"
