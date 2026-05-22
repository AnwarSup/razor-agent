"""Base notification adapter — common interface for all platforms."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class NotificationResult:
    """Standard result from a notification dispatch.

    Attributes:
        success: Whether the message was delivered.
        platform: The platform name (telegram, whatsapp, wecom, etc.).
        detail: Human-readable status message.
        raw: Raw API response or error details.
    """
    success: bool
    platform: str
    detail: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class BaseNotificationAdapter:
    """Abstract base for platform notification adapters.

    Subclasses must implement ``send()``.
    Environment config is loaded automatically from ``os.environ``.
    """

    platform: str = "generic"

    @classmethod
    def send(
        cls,
        message: str,
        *,
        target: str | None = None,
        **kwargs: Any,
    ) -> NotificationResult:
        """Send a notification message.

        Args:
            message: The message text to send.
            target: Platform-specific target identifier (chat_id, phone, etc.).
            **kwargs: Platform-specific options.

        Returns:
            NotificationResult with delivery status.
        """
        raise NotImplementedError

    @classmethod
    def check_config(cls) -> tuple[bool, str]:
        """Check if the adapter is configured (has required env vars).

        Returns:
            (configured: bool, message: str)
        """
        return False, "Not implemented"
