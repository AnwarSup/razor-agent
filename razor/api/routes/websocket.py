"""WebSocket Real-time Communication — bidirectional agent↔client.

Features (v2 — deepened):
- Multiple named rooms for isolated communication channels
- Per-connection metadata (session_id, tenant_id, user info)
- Broadcast to room, send to specific connection
- Message types: execution_update, execution_stream, chat, system, ping/pong, tool_call
- Per-connection rate limiting (max messages per second)
- Message size limits (DoS protection)
- Connection heartbeat with dead connection cleanup
- Room message history (configurable, last N messages)
- Backpressure: max pending messages per connection
- Thread-safe connection registry
- Integration with ExecutionEngine for live execution streaming

Zero external deps beyond FastAPI WebSocket (already in project).
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, Query
from starlette.websockets import WebSocketState


class MessageType(str, Enum):
    EXECUTION_UPDATE = "execution_update"
    EXECUTION_STREAM = "execution_stream"
    CHAT = "chat"
    SYSTEM = "system"
    PING = "ping"
    PONG = "pong"
    ERROR = "error"
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"
    TOOL_CALL = "tool_call"


# ── Message size and rate limits ────────────────────────────────────

MAX_MESSAGE_SIZE = 65536  # 64KB
MAX_RATE_PER_SECOND = 20  # messages per second per connection
MAX_PENDING_SENDS = 100   # backpressure: max queued sends per connection
ROOM_HISTORY_SIZE = 50    # last N messages per room


@dataclass
class WSConnection:
    """Wrapper for a WebSocket connection with metadata."""

    ws: WebSocket
    connection_id: str = field(default_factory=lambda: str(uuid.uuid4())[:12])
    session_id: str | None = None
    tenant_id: str = "default"
    rooms: set[str] = field(default_factory=set)
    connected_at: float = field(default_factory=time.time)
    last_ping: float = field(default_factory=time.time)
    message_count: int = 0
    # Rate limiting
    _rate_tokens: float = field(default=MAX_RATE_PER_SECOND, repr=False)
    _rate_last_refill: float = field(default_factory=time.monotonic, repr=False)
    _rate_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    # Backpressure
    _pending_sends: int = field(default=0, repr=False)
    _dropped_messages: int = field(default=0, repr=False)

    def check_rate_limit(self) -> bool:
        """Check if this connection is within rate limits. Returns True if allowed."""
        with self._rate_lock:
            now = time.monotonic()
            elapsed = now - self._rate_last_refill
            self._rate_tokens = min(MAX_RATE_PER_SECOND, self._rate_tokens + elapsed * MAX_RATE_PER_SECOND)
            self._rate_last_refill = now
            if self._rate_tokens >= 1.0:
                self._rate_tokens -= 1.0
                return True
            return False

    def check_backpressure(self) -> bool:
        """Check if send queue is within limits. Returns True if OK."""
        return self._pending_sends < MAX_PENDING_SENDS

    async def send_json(self, data: dict[str, Any]) -> bool:
        """Send JSON to this connection. Returns False if send fails."""
        if not self.check_backpressure():
            self._dropped_messages += 1
            return False
        try:
            if self.ws.client_state == WebSocketState.CONNECTED:
                self._pending_sends += 1
                await self.ws.send_json(data)
                self._pending_sends = max(0, self._pending_sends - 1)
                self.message_count += 1
                return True
        except Exception:
            self._pending_sends = max(0, self._pending_sends - 1)
        return False

    async def send_event(self, event_type: str, data: dict[str, Any]) -> bool:
        """Send a structured event."""
        return await self.send_json({
            "type": event_type,
            "data": data,
            "connection_id": self.connection_id,
            "timestamp": time.time(),
        })

    def to_dict(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "session_id": self.session_id,
            "tenant_id": self.tenant_id,
            "rooms": list(self.rooms),
            "connected_at": self.connected_at,
            "uptime_s": round(time.time() - self.connected_at, 1),
            "last_ping_ago_s": round(time.time() - self.last_ping, 1),
            "message_count": self.message_count,
            "pending_sends": self._pending_sends,
            "dropped_messages": self._dropped_messages,
        }


class WSRoom:
    """A named room that groups connections with message history."""

    def __init__(self, name: str, max_connections: int = 100, history_size: int = ROOM_HISTORY_SIZE):
        self.name = name
        self.max_connections = max_connections
        self._connections: dict[str, WSConnection] = {}
        self._lock = threading.Lock()
        self.created_at = time.time()
        self._history: deque[dict[str, Any]] = deque(maxlen=history_size)

    def add(self, conn: WSConnection) -> bool:
        with self._lock:
            if len(self._connections) >= self.max_connections:
                return False
            self._connections[conn.connection_id] = conn
            conn.rooms.add(self.name)
            return True

    def remove(self, conn: WSConnection) -> None:
        with self._lock:
            self._connections.pop(conn.connection_id, None)
            conn.rooms.discard(self.name)

    def connection_count(self) -> int:
        with self._lock:
            return len(self._connections)

    def get_connections(self) -> list[WSConnection]:
        with self._lock:
            return list(self._connections.values())

    def add_to_history(self, event_type: str, data: dict[str, Any]) -> None:
        """Add a message to room history."""
        self._history.append({
            "type": event_type,
            "data": data,
            "timestamp": time.time(),
        })

    def get_history(self, limit: int = 20) -> list[dict[str, Any]]:
        """Get recent room message history."""
        items = list(self._history)
        return items[-limit:]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "connections": self.connection_count(),
            "max_connections": self.max_connections,
            "history_size": len(self._history),
            "created_at": self.created_at,
        }


class WebSocketManager:
    """Manages WebSocket connections, rooms, and message routing.

    Thread-safe. Singleton pattern for global access.

    Usage:
        manager = WebSocketManager()
        # In FastAPI WebSocket endpoint:
        conn = await manager.connect(ws, tenant_id="user1")
        await manager.join_room(conn, "execution-abc123")
        await manager.broadcast_to_room("execution-abc123", {"type": "progress", "step": 1})
    """

    def __init__(self, max_connections: int = 500):
        self.max_connections = max_connections
        self._connections: dict[str, WSConnection] = {}
        self._rooms: dict[str, WSRoom] = {}
        self._lock = threading.Lock()
        self._default_rooms = ["global", "system"]
        self._heartbeat_task: asyncio.Task | None = None

        # Create default rooms
        for room_name in self._default_rooms:
            self._rooms[room_name] = WSRoom(room_name)

    async def connect(self, ws: WebSocket, tenant_id: str = "default",
                      session_id: str | None = None) -> WSConnection | None:
        """Accept and register a new WebSocket connection."""
        # Validate tenant_id
        if not tenant_id or not isinstance(tenant_id, str) or len(tenant_id) > 128:
            tenant_id = "default"

        with self._lock:
            if len(self._connections) >= self.max_connections:
                await ws.close(code=1013, reason="Max connections reached")
                return None

        try:
            await ws.accept()
        except Exception:
            return None

        conn = WSConnection(
            ws=ws,
            tenant_id=tenant_id,
            session_id=session_id,
        )

        with self._lock:
            self._connections[conn.connection_id] = conn

        # Auto-join global room
        self.join_room(conn, "global")

        # Send welcome
        await conn.send_event("system", {
            "message": "Connected to Razor Agent",
            "connection_id": conn.connection_id,
            "rooms": list(conn.rooms),
            "rate_limit": MAX_RATE_PER_SECOND,
            "max_message_size": MAX_MESSAGE_SIZE,
        })

        # Start heartbeat if not running
        self._ensure_heartbeat()

        return conn

    def disconnect(self, conn: WSConnection) -> None:
        """Remove a connection and leave all rooms."""
        with self._lock:
            self._connections.pop(conn.connection_id, None)

        # Leave all rooms (take a snapshot to avoid mutation during iteration)
        rooms_snapshot = frozenset(conn.rooms)
        for room_name in rooms_snapshot:
            room = self._rooms.get(room_name)
            if room:
                room.remove(conn)
                conn.rooms.discard(room_name)

    def join_room(self, conn: WSConnection, room_name: str) -> bool:
        """Join a connection to a room (create if not exists)."""
        with self._lock:
            if room_name not in self._rooms:
                self._rooms[room_name] = WSRoom(room_name)
            room = self._rooms[room_name]

        success = room.add(conn)

        # Send room history on join (if any)
        if success:
            history = room.get_history(limit=20)
            if history:
                # Fire and forget — don't block on history send
                asyncio.get_event_loop().create_task(
                    conn.send_event("system", {
                        "message": f"Room history ({len(history)} messages)",
                        "room": room_name,
                        "history": history,
                    })
                ) if asyncio.get_event_loop().is_running() else None

        return success

    def leave_room(self, conn: WSConnection, room_name: str) -> None:
        """Remove a connection from a room."""
        if room_name in self._default_rooms:
            return  # Never remove default rooms
        room = self._rooms.get(room_name)
        if room:
            room.remove(conn)
            if room.connection_count() == 0:
                with self._lock:
                    self._rooms.pop(room_name, None)

    async def send_to(self, connection_id: str, event_type: str, data: dict[str, Any]) -> bool:
        """Send to a specific connection."""
        conn = self._connections.get(connection_id)
        if conn:
            return await conn.send_event(event_type, data)
        return False

    async def broadcast_to_room(self, room_name: str, event_type: str,
                                data: dict[str, Any], exclude: str | None = None) -> int:
        """Broadcast to all connections in a room. Returns count of successful sends."""
        room = self._rooms.get(room_name)
        if not room:
            return 0

        # Save to room history
        room.add_to_history(event_type, data)

        sent = 0
        for conn in room.get_connections():
            if conn.connection_id != exclude:
                if await conn.send_event(event_type, data):
                    sent += 1
        return sent

    async def broadcast_to_all(self, event_type: str, data: dict[str, Any]) -> int:
        """Broadcast to all connected clients."""
        with self._lock:
            conns = list(self._connections.values())
        sent = 0
        for conn in conns:
            if await conn.send_event(event_type, data):
                sent += 1
        return sent

    def get_connection(self, connection_id: str) -> WSConnection | None:
        with self._lock:
            return self._connections.get(connection_id)

    def get_connections(self) -> list[dict[str, Any]]:
        with self._lock:
            return [c.to_dict() for c in self._connections.values()]

    def get_rooms(self) -> list[dict[str, Any]]:
        with self._lock:
            return [r.to_dict() for r in self._rooms.values()]

    def get_room_history(self, room_name: str, limit: int = 20) -> list[dict[str, Any]]:
        """Get message history for a room."""
        room = self._rooms.get(room_name)
        if not room:
            return []
        return room.get_history(limit)

    def get_stats(self) -> dict[str, Any]:
        total_dropped = sum(c._dropped_messages for c in self._connections.values())
        return {
            "total_connections": len(self._connections),
            "total_rooms": len(self._rooms),
            "max_connections": self.max_connections,
            "total_dropped_messages": total_dropped,
            "connections": self.get_connections(),
            "rooms": self.get_rooms(),
        }

    async def handle_message(self, conn: WSConnection, raw: str) -> None:
        """Handle incoming WebSocket message with rate limiting and validation."""
        # Rate limit check
        if not conn.check_rate_limit():
            await conn.send_event("error", {
                "message": "Rate limit exceeded",
                "retry_after_s": 1.0 / MAX_RATE_PER_SECOND,
            })
            return

        # Size check
        if len(raw) > MAX_MESSAGE_SIZE:
            await conn.send_event("error", {
                "message": f"Message too large (max {MAX_MESSAGE_SIZE} bytes)",
            })
            return

        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            await conn.send_event("error", {"message": "Invalid JSON"})
            return

        if not isinstance(msg, dict):
            await conn.send_event("error", {"message": "Expected JSON object"})
            return

        msg_type = msg.get("type", "")
        data = msg.get("data", {})
        if not isinstance(data, dict):
            await conn.send_event("error", {"message": "data must be an object"})
            return

        if msg_type == MessageType.PING:
            conn.last_ping = time.time()
            await conn.send_event("pong", {"timestamp": time.time()})

        elif msg_type == MessageType.SUBSCRIBE:
            room = data.get("room", "")
            if room and isinstance(room, str) and len(room) < 256:
                self.join_room(conn, room)
                await conn.send_event("system", {
                    "message": f"Joined room: {room}",
                    "room": room,
                })

        elif msg_type == MessageType.UNSUBSCRIBE:
            room = data.get("room", "")
            if room and isinstance(room, str):
                self.leave_room(conn, room)
                await conn.send_event("system", {
                    "message": f"Left room: {room}",
                    "room": room,
                })

        elif msg_type == MessageType.CHAT:
            # Broadcast chat to room
            room = data.get("room", "global")
            if not isinstance(room, str):
                room = "global"
            message = data.get("message", "")
            if not isinstance(message, str):
                message = str(message)
            await self.broadcast_to_room(room, "chat", {
                "from": conn.connection_id,
                "tenant_id": conn.tenant_id,
                "message": message,
                "room": room,
            }, exclude=conn.connection_id)

        elif msg_type == MessageType.EXECUTION_STREAM:
            # Stream execution progress — typically called by backend, not client
            # But clients can subscribe to execution rooms
            execution_id = data.get("execution_id", "")
            step = data.get("step", {})
            if execution_id and isinstance(execution_id, str):
                room = f"execution-{execution_id}"
                await self.broadcast_to_room(room, "execution_stream", {
                    "execution_id": execution_id,
                    "step": step,
                    "from": conn.connection_id,
                })

        elif msg_type == MessageType.TOOL_CALL:
            # Tool call progress streaming
            execution_id = data.get("execution_id", "")
            tool_name = data.get("tool_name", "")
            status = data.get("status", "running")
            if execution_id and isinstance(execution_id, str):
                room = f"execution-{execution_id}"
                await self.broadcast_to_room(room, "tool_call", {
                    "execution_id": execution_id,
                    "tool_name": tool_name,
                    "status": status,
                    "result_preview": str(data.get("result", ""))[:200],
                    "from": conn.connection_id,
                })

        else:
            await conn.send_event("error", {
                "message": f"Unknown message type: {msg_type}",
                "valid_types": [t.value for t in MessageType],
            })

    def _ensure_heartbeat(self) -> None:
        """Start heartbeat task if not already running."""
        if self._heartbeat_task is None or self._heartbeat_task.done():
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    self._heartbeat_task = loop.create_task(self._heartbeat_loop())
            except RuntimeError:
                pass  # No event loop — will be started later

    async def _heartbeat_loop(self) -> None:
        """Periodic heartbeat to detect and clean up dead connections."""
        while True:
            try:
                await asyncio.sleep(30)  # Check every 30 seconds
                now = time.time()
                dead: list[WSConnection] = []

                with self._lock:
                    conns = list(self._connections.values())
                for conn in conns:
                    # No ping in 120 seconds = likely dead
                    if now - conn.last_ping > 120:
                        # Try sending a ping
                        try:
                            if conn.ws.client_state == WebSocketState.CONNECTED:
                                await conn.ws.send_json({"type": "ping", "timestamp": now})
                        except Exception:
                            dead.append(conn)

                for conn in dead:
                    self.disconnect(conn)

            except asyncio.CancelledError:
                break
            except Exception:
                pass  # Never crash the heartbeat


# ── Singleton ──────────────────────────────────────────────────────

_ws_manager: WebSocketManager | None = None
_ws_lock = threading.Lock()


def get_ws_manager() -> WebSocketManager:
    global _ws_manager
    if _ws_manager is None:
        with _ws_lock:
            if _ws_manager is None:
                _ws_manager = WebSocketManager()
    return _ws_manager


# ── FastAPI Router ─────────────────────────────────────────────────

router = APIRouter(tags=["websocket"])


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    tenant_id: str = Query(default="default"),
    session_id: str | None = Query(default=None),
    token: str | None = Query(default=None),
):
    """WebSocket endpoint for real-time communication.

    Query params:
        tenant_id: Tenant identifier (default: "default")
        session_id: Optional session identifier
        token: Optional auth token

    Client sends JSON messages with {"type": "...", "data": {...}}.
    Server sends JSON events with {"type": "...", "data": {...}, "connection_id": "...", "timestamp": ...}.
    """
    # Auth check (optional — only if token is provided via query param)
    if token:
        expected = os.environ.get("RAZOR_API_TOKEN", "")
        if expected:
            import hmac as _hmac
            if not _hmac.compare_digest(token, expected):
                await websocket.close(code=4001, reason="Invalid token")
                return

    manager = get_ws_manager()
    conn = await manager.connect(websocket, tenant_id=tenant_id, session_id=session_id)
    if not conn:
        return

    try:
        while True:
            raw = await websocket.receive_text()
            await manager.handle_message(conn, raw)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        manager.disconnect(conn)


@router.get("/ws/stats")
async def ws_stats():
    """Get WebSocket connection statistics."""
    return get_ws_manager().get_stats()


@router.get("/ws/rooms/{room_name}/history")
async def ws_room_history(room_name: str, limit: int = 20):
    """Get message history for a room."""
    return {"room": room_name, "messages": get_ws_manager().get_room_history(room_name, limit)}
