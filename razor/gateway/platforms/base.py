"""Base platform adapter — abstract interface for messaging platforms."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable

logger = logging.getLogger(__name__)


@dataclass
class PlatformMessage:
    """Normalized incoming message from any platform."""
    platform: str  # "telegram", "discord", "slack", etc.
    chat_id: str
    thread_id: str | None = None
    user_id: str = ""
    username: str = ""
    text: str = ""
    message_id: str = ""
    reply_to: str | None = None
    media: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    timestamp: float = 0.0

    @property
    def is_command(self) -> bool:
        """Check if message is a slash command."""
        return self.text.startswith("/")

    @property
    def command(self) -> str | None:
        """Extract command name from message."""
        if not self.is_command:
            return None
        parts = self.text.split(maxsplit=1)
        cmd = parts[0].lstrip("/")
        # Strip bot mention (@botname)
        if "@" in cmd:
            cmd = cmd.split("@")[0]
        return cmd

    @property
    def command_args(self) -> str:
        """Extract arguments after command."""
        if not self.is_command:
            return ""
        parts = self.text.split(maxsplit=1)
        return parts[1] if len(parts) > 1 else ""


@dataclass
class PlatformResponse:
    """Outgoing message to a platform."""
    text: str
    reply_to: str | None = None
    parse_mode: str | None = None  # "markdown", "html", None
    media: list[dict[str, Any]] = field(default_factory=list)
    buttons: list[list[dict[str, str]]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


# Type for message handler callback
MessageHandler = Callable[[PlatformMessage], PlatformResponse | None]


class BasePlatform(ABC):
    """Abstract base for messaging platform adapters.

    Each platform adapter implements:
    - connect() / disconnect() lifecycle
    - poll or webhook for receiving messages
    - send() for delivering responses
    - command registration
    """

    platform_name: str = "unknown"

    def __init__(self, config: dict[str, Any] | None = None):
        self.config = config or {}
        self._connected = False
        self._handler: MessageHandler | None = None
        self._command_handlers: dict[str, MessageHandler] = {}

    @property
    def is_connected(self) -> bool:
        return self._connected

    def set_handler(self, handler: MessageHandler) -> None:
        """Set the default message handler."""
        self._handler = handler

    def register_command(self, command: str, handler: MessageHandler) -> None:
        """Register a slash command handler."""
        self._command_handlers[command] = handler

    @abstractmethod
    def connect(self) -> bool:
        """Connect to the platform. Returns True on success."""
        ...

    @abstractmethod
    def disconnect(self) -> None:
        """Disconnect from the platform."""
        ...

    @abstractmethod
    def send(self, chat_id: str, response: PlatformResponse, thread_id: str | None = None) -> bool:
        """Send a response to a chat."""
        ...

    @abstractmethod
    def poll(self, timeout: float = 30.0) -> list[PlatformMessage]:
        """Poll for new messages. Returns list of normalized messages."""
        ...

    def process_message(self, msg: PlatformMessage) -> PlatformResponse | None:
        """Route a message to the appropriate handler.

        Commands (/help, /status) go to command handlers.
        Regular messages go to the default handler.
        """
        if msg.is_command and msg.command in self._command_handlers:
            return self._command_handlers[msg.command](msg)

        if self._handler:
            return self._handler(msg)

        return None

    def status(self) -> dict[str, Any]:
        """Return platform status."""
        return {
            "platform": self.platform_name,
            "connected": self._connected,
            "commands": list(self._command_handlers.keys()),
        }
