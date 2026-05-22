"""Razor Notifications — multi-platform message dispatch.

Send messages to Telegram, WhatsApp, WeChat Work (WeCom), and more.
Each platform is implemented as a lightweight adapter with zero persistent
daemon state — just fire-and-forget API calls.

Usage:
    >>> from razor.notifications.dispatch import send_message
    >>> send_message("telegram", "Hello from Razor!", chat_id="123456")
    {"success": True, "platform": "telegram", ...}

Environment variables (set in providers.env or system env):
    TELEGRAM_BOT_TOKEN    — Bot token from @BotFather
    WHATSAPP_API_TOKEN    — WhatsApp Cloud API / Twilio token
    WHATSAPP_PHONE_NUMBER — Sender phone number
    WECOM_WEBHOOK_URL     — WeCom (WeChat Work) robot webhook URL
    WECOM_CORP_ID         — WeCom Corp ID (optional, for message-type)
    WECOM_CORP_SECRET     — WeCom secret (optional)
    WECOM_AGENT_ID        — WeCom app agent ID (optional)
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = [
    "NotificationResult",
    "BaseNotificationAdapter",
]

from razor.notifications.base import NotificationResult, BaseNotificationAdapter
