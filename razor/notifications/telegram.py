"""Telegram notification adapter — Bot API via HTTP.

Uses the Telegram Bot API directly via httpx to send messages.
No persistent state, no polling, no webhooks — just fire-and-forget.

Env vars:
    TELEGRAM_BOT_TOKEN  — required, from @BotFather
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from razor.notifications.base import BaseNotificationAdapter, NotificationResult


class TelegramAdapter(BaseNotificationAdapter):
    """Send messages to Telegram via Bot API."""

    platform = "telegram"
    _api_base = "https://api.telegram.org/bot"

    @classmethod
    def _token(cls) -> str | None:
        return os.getenv("TELEGRAM_BOT_TOKEN", "").strip() or None

    @classmethod
    def send(
        cls,
        message: str,
        *,
        target: str | None = None,
        chat_id: str | None = None,
        parse_mode: str = "Markdown",
        disable_web_page_preview: bool = False,
        **kwargs: Any,
    ) -> NotificationResult:
        token = cls._token()
        if not token:
            return NotificationResult(
                success=False,
                platform=cls.platform,
                detail="TELEGRAM_BOT_TOKEN not set",
                raw={"error": "missing env TELEGRAM_BOT_TOKEN"},
            )

        cid = target or chat_id
        if not cid:
            return NotificationResult(
                success=False,
                platform=cls.platform,
                detail="No chat_id or target provided",
            )

        url = f"{cls._api_base}{token}/sendMessage"
        payload = {
            "chat_id": cid,
            "text": message,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, json=payload)
                data = resp.json()
        except Exception as exc:
            return NotificationResult(
                success=False,
                platform=cls.platform,
                detail=f"HTTP error: {exc}",
                raw={"exception": str(exc)},
            )

        if resp.status_code == 200 and data.get("ok"):
            return NotificationResult(
                success=True,
                platform=cls.platform,
                detail=f"Sent to Telegram chat {cid}",
                raw=data,
            )

        return NotificationResult(
            success=False,
            platform=cls.platform,
            detail=data.get("description", "Unknown API error"),
            raw=data,
        )

    @classmethod
    def check_config(cls) -> tuple[bool, str]:
        if cls._token():
            return True, "TELEGRAM_BOT_TOKEN is set"
        return False, "TELEGRAM_BOT_TOKEN missing"
