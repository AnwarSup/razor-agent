"""Notification dispatch — resolve platform and send message.

Auto-discovers configured platforms and dispatches to the correct adapter.

Usage:
    >>> from razor.notifications.dispatch import send_message, notify
    >>> result = send_message("telegram", "Hello!", chat_id="123456")
    >>> result = send_message("telegram:123456", "Hello!")  # compound target

    >>> results = notify("Hello World")
    # sends to ALL configured platforms
"""

from __future__ import annotations

from typing import Any

from razor.notifications.base import NotificationResult
from razor.notifications.telegram import TelegramAdapter
from razor.notifications.whatsapp import WhatsAppAdapter
from razor.notifications.wecom import WeComAdapter

# Platform registry
_ADAPTERS: dict[str, type] = {
    "telegram": TelegramAdapter,
    "whatsapp": WhatsAppAdapter,
    "wecom": WeComAdapter,
    "wechat": WeComAdapter,  # alias
}


def _parse_target(target: str) -> tuple[str, str | None]:
    """Parse ``platform:identifier`` into (platform, identifier).

    Examples:
        telegram:123456    → ("telegram", "123456")
        whatsapp:+62812    → ("whatsapp", "+62812")
        telegram           → ("telegram", None)
    """
    parts = target.split(":", 1)
    platform = parts[0].strip().lower()
    identifier = parts[1].strip() if len(parts) > 1 else None
    return platform, identifier


def send_message(
    platform_or_target: str,
    message: str,
    *,
    target: str | None = None,
    **kwargs: Any,
) -> NotificationResult:
    """Send a message to a specific platform.

    Args:
        platform_or_target: Platform name (e.g. "telegram") or compound
            target (e.g. "telegram:123456").
        message: Message text to send.
        target: Target identifier (chat_id, phone, etc.).
        **kwargs: Platform-specific options.

    Returns:
        NotificationResult with delivery status.
    """
    # Check if the arg is a compound target like "telegram:123456"
    if ":" in platform_or_target and target is None:
        plat, ident = _parse_target(platform_or_target)
        return _dispatch(plat, message, target=ident, **kwargs)

    return _dispatch(platform_or_target, message, target=target or kwargs.pop("chat_id", None), **kwargs)


def _dispatch(platform: str, message: str, *, target: str | None = None, **kwargs: Any) -> NotificationResult:
    """Internal dispatch to registered adapter."""
    adapter_cls = _ADAPTERS.get(platform)
    if not adapter_cls:
        return NotificationResult(
            success=False,
            platform=platform,
            detail=f"Unknown platform '{platform}'. Registered: {list(_ADAPTERS.keys())}",
        )

    try:
        return adapter_cls.send(message, target=target, **kwargs)
    except Exception as exc:
        return NotificationResult(
            success=False,
            platform=platform,
            detail=f"Adapter error: {exc}",
            raw={"exception": str(exc)},
        )


def notify(message: str) -> list[NotificationResult]:
    """Send a notification to ALL configured platforms.

    Only sends to platforms that have their required env vars set.

    Args:
        message: Message text to send.

    Returns:
        List of NotificationResult, one per configured platform.
    """
    results: list[NotificationResult] = []
    for platform, adapter_cls in _ADAPTERS.items():
        configured, _ = adapter_cls.check_config()
        if configured:
            results.append(_dispatch(platform, message))
    return results


def list_configured() -> dict[str, bool]:
    """Return mapping of platform → is_configured."""
    return {name: cls.check_config()[0] for name, cls in _ADAPTERS.items()}
