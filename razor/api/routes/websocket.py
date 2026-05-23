"""WebSocket Real-time Communication — bidirectional agent↔client.

Features:
- Multiple named rooms for isolated communication channels
- Per-connection metadata (session_id, tenant_id, user info)
- Broadcast to room, send to specific connection
- Message types: execution_update, chat, system, ping/pong
- Connection lifecycle management (connect, disconnect, heartbeat)
- Thread-safe connection registry
- Integration with ExecutionEngine for live execution streaming

Zero external deps beyond FastAPI WebSocket (already in project).
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from razor.api.auth import require_token


class MessageType(str, Enum):
    EXECUTION_UPDATE = "execution_update"
    CHAT = "chat"
    SYSTEM = "system"
    PING = "ping"
    PONG = "pong"
    ERROR = "error"
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"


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

    async def send_json(self, data: dict[str, Any]) -> bool:
        """Send JSON to this connection. Returns False if send fails."""
        try:
            if self.ws.client_state == WebSocketState.CONNECTED:
                await self.ws.send_json(data)
                self.message_count += 1
                return True
        except Exception:
            pass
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
        }


class WSRoom:
    """A named room that groups connections."""

    def __init__(self, name: str, max_connections: int = 100):
        self.name = name
        self.max_connections = max_connections
        self._connections: dict[str, WSConnection] = {}
        self._lock = threading.Lock()
        self.created_at = time.time()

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

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "connections": self.connection_count(),
            "max_connections": self.max_connections,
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

        # Create default rooms
        for room_name in self._default_rooms:
            self._rooms[room_name] = WSRoom(room_name)

    async def connect(self, ws: WebSocket, tenant_id: str = "default",
                      session_id: str | None = None) -> WSConnection | None:
        """Accept and register a new WebSocket connection."""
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
        })

        return conn

    def disconnect(self, conn: WSConnection) -> None:
        """Remove a connection and leave all rooms."""
        with self._lock:
            self._connections.pop(conn.connection_id, None)

        # Leave all rooms
        for room_name in list(conn.rooms):
            room = self._rooms.get(room_name)
            if room:
                room.remove(conn)

    def join_room(self, conn: WSConnection, room_name: str) -> bool:
        """Join a connection to a room (create if not exists)."""
        with self._lock:
            if room_name not in self._rooms:
                self._rooms[room_name] = WSRoom(room_name)
            room = self._rooms[room_name]

        return room.add(conn)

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

        sent = 0
        for conn in room.get_connections():
            if conn.connection_id != exclude:
                if await conn.send_event(event_type, data):
                    sent += 1
        return sent

    async def broadcast_to_all(self, event_type: str, data: dict[str, Any]) -> int:
        """Broadcast to all connected clients."""
        sent = 0
        for conn in list(self._connections.values()):
            if await conn.send_event(event_type, data):
                sent += 1
        return sent

    def get_connection(self, connection_id: str) -> WSConnection | None:
        return self._connections.get(connection_id)

    def get_connections(self) -> list[dict[str, Any]]:
        return [c.to_dict() for c in self._connections.values()]

    def get_rooms(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self._rooms.values()]

    def get_stats(self) -> dict[str, Any]:
        return {
            "total_connections": len(self._connections),
            "total_rooms": len(self._rooms),
            "max_connections": self.max_connections,
            "connections": self.get_connections(),
            "rooms": self.get_rooms(),
        }

    async def handle_message(self, conn: WSConnection, raw: str) -> None:
        """Handle incoming WebSocket message."""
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
            if room:
                self.leave_room(conn, room)
                await conn.send_event("system", {
                    "message": f"Left room: {room}",
                    "room": room,
                })

        elif msg_type == MessageType.CHAT:
            # Broadcast chat to room
            room = data.get("room", "global")
            await self.broadcast_to_room(room, "chat", {
                "from": conn.connection_id,
                "tenant_id": conn.tenant_id,
                "message": data.get("message", ""),
                "room": room,
            }, exclude=conn.connection_id)

        else:
            await conn.send_event("error", {
                "message": f"Unknown message type: {msg_type}",
            })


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
async def websocket_endpoint(websocket: WebSocket, tenant_id: str = "default",
                              session_id: str | None = None):
    """WebSocket endpoint for real-time communication.

    Query params:
        tenant_id: Tenant identifier (default: "default")
        session_id: Optional session identifier

    Client sends JSON messages with {"type": "...", "data": {...}}.
    Server sends JSON events with {"type": "...", "data": {...}, "connection_id": "...", "timestamp": ...}.
    """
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
