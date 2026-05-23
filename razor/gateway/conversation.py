"""Conversation manager — session-aware message routing for gateway platforms."""
from __future__ import annotations

import time
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Message:
    """A single message in a conversation."""
    role: str  # "user" | "assistant" | "system"
    content: str
    timestamp: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp,
            "metadata": self.metadata,
        }


@dataclass
class ConversationSession:
    """A conversation session bound to a platform chat."""
    session_id: str  # "{platform}:{chat_id}" or "{platform}:{chat_id}:{thread_id}"
    platform: str
    chat_id: str
    thread_id: str | None = None
    messages: deque = field(default_factory=lambda: deque(maxlen=100))
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def message_count(self) -> int:
        return len(self.messages)

    def add_message(self, role: str, content: str, **metadata: Any) -> Message:
        """Add a message to the session."""
        msg = Message(role=role, content=content, metadata=metadata)
        self.messages.append(msg)
        self.last_active = time.time()
        return msg

    def get_history(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Get message history as list of dicts."""
        msgs = list(self.messages)
        if limit:
            msgs = msgs[-limit:]
        return [m.to_dict() for m in msgs]

    def get_context_window(self, max_messages: int = 20) -> list[dict[str, Any]]:
        """Get recent messages for LLM context."""
        return self.get_history(limit=max_messages)

    def clear(self) -> None:
        """Clear message history."""
        self.messages.clear()
        self.last_active = time.time()

    def is_stale(self, timeout: float = 3600.0) -> bool:
        """Check if session has been inactive for too long.

        Args:
            timeout: Seconds of inactivity before stale (default 3600 = 1 hour).
        """
        return (time.time() - self.last_active) > timeout


class ConversationManager:
    """Manages conversation sessions across multiple platforms.

    Thread-safe. Sessions are keyed by "{platform}:{chat_id}".
    Auto-creates sessions on first message.
    """

    def __init__(self, max_sessions: int = 1000, session_timeout: float = 3600.0):
        self._sessions: dict[str, ConversationSession] = {}
        self._lock = threading.Lock()
        self._max_sessions = max_sessions
        self._session_timeout = session_timeout

    def get_or_create(
        self,
        platform: str,
        chat_id: str,
        thread_id: str | None = None,
    ) -> ConversationSession:
        """Get existing session or create new one."""
        key = self._session_key(platform, chat_id, thread_id)

        with self._lock:
            if key in self._sessions:
                return self._sessions[key]

            # Evict stale sessions if at capacity
            if len(self._sessions) >= self._max_sessions:
                self._evict_stale()

            session = ConversationSession(
                session_id=key,
                platform=platform,
                chat_id=chat_id,
                thread_id=thread_id,
            )
            self._sessions[key] = session
            return session

    def get(self, platform: str, chat_id: str, thread_id: str | None = None) -> ConversationSession | None:
        """Get existing session without creating."""
        key = self._session_key(platform, chat_id, thread_id)
        with self._lock:
            return self._sessions.get(key)

    def remove(self, platform: str, chat_id: str, thread_id: str | None = None) -> bool:
        """Remove a session."""
        key = self._session_key(platform, chat_id, thread_id)
        with self._lock:
            return self._sessions.pop(key, None) is not None

    def list_sessions(self, platform: str | None = None) -> list[dict[str, Any]]:
        """List active sessions, optionally filtered by platform."""
        with self._lock:
            sessions = list(self._sessions.values())

        if platform:
            sessions = [s for s in sessions if s.platform == platform]

        return [
            {
                "session_id": s.session_id,
                "platform": s.platform,
                "chat_id": s.chat_id,
                "thread_id": s.thread_id,
                "message_count": s.message_count,
                "last_active": s.last_active,
            }
            for s in sorted(sessions, key=lambda s: s.last_active, reverse=True)
        ]

    def stats(self) -> dict[str, Any]:
        """Get conversation manager stats."""
        with self._lock:
            sessions = list(self._sessions.values())

        platform_counts: dict[str, int] = defaultdict(int)
        total_messages = 0
        for s in sessions:
            platform_counts[s.platform] += 1
            total_messages += s.message_count

        return {
            "total_sessions": len(sessions),
            "total_messages": total_messages,
            "by_platform": dict(platform_counts),
            "max_sessions": self._max_sessions,
        }

    def cleanup_stale(self) -> int:
        """Remove stale sessions. Returns count removed."""
        removed = 0
        with self._lock:
            stale_keys = [
                key for key, session in self._sessions.items()
                if (time.time() - session.last_active) > self._session_timeout
            ]
            for key in stale_keys:
                del self._sessions[key]
                removed += 1
        return removed

    def _session_key(self, platform: str, chat_id: str, thread_id: str | None = None) -> str:
        base = f"{platform}:{chat_id}"
        if thread_id:
            base += f":{thread_id}"
        return base

    def _evict_stale(self) -> None:
        """Evict stale sessions to make room. Must be called under lock."""
        now = time.time()
        stale_keys = [
            key for key, session in self._sessions.items()
            if (now - session.last_active) > self._session_timeout
        ]
        for key in stale_keys[:10]:  # Evict up to 10
            del self._sessions[key]

        # If still at capacity, evict oldest
        if len(self._sessions) >= self._max_sessions:
            oldest_key = min(
                self._sessions.keys(),
                key=lambda k: self._sessions[k].last_active,
            )
            del self._sessions[oldest_key]
