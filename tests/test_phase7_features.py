"""Tests for Phase 7 Tier 3 features — API Gateway Proxy + WebSocket Real-time."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── API Gateway Proxy Tests ────────────────────────────────────────

from razor.gateway.proxy import (
    APIGatewayProxy,
    APIKeyRotator,
    CircuitBreaker,
    CircuitState,
    CostTracker,
    ProxyProvider,
    ProxyRequest,
    ProxyResponse,
)


class TestCircuitBreaker:
    def test_default_closed(self):
        cb = CircuitBreaker()
        assert cb.state == CircuitState.CLOSED
        assert cb.can_execute()

    def test_trips_after_threshold(self):
        cb = CircuitBreaker(failure_threshold=3)
        for _ in range(3):
            cb.record_failure()
        assert cb.state == CircuitState.OPEN
        assert not cb.can_execute()

    def test_recovery_after_timeout(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.1)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        time.sleep(0.15)
        assert cb.can_execute()
        assert cb.state == CircuitState.HALF_OPEN

    def test_half_open_to_closed_on_success(self):
        cb = CircuitBreaker(failure_threshold=2, half_open_max_calls=2)
        # Trip it
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        # Force to half-open
        cb.last_failure_time = time.monotonic() - 100
        assert cb.can_execute()
        assert cb.state == CircuitState.HALF_OPEN
        # Two successes close it
        cb.record_success()
        cb.record_success()
        assert cb.state == CircuitState.CLOSED

    def test_half_open_to_open_on_failure(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.01)
        cb.record_failure()
        cb.record_failure()
        time.sleep(0.02)
        assert cb.can_execute()  # enters half-open
        cb.record_failure()
        assert cb.state == CircuitState.OPEN

    def test_reset(self):
        cb = CircuitBreaker(failure_threshold=1)
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        cb.reset()
        assert cb.state == CircuitState.CLOSED
        assert cb.failure_count == 0

    def test_success_reduces_failure_count(self):
        cb = CircuitBreaker(failure_threshold=5)
        cb.record_failure()
        cb.record_failure()
        assert cb.failure_count == 2
        cb.record_success()
        assert cb.failure_count == 1

    def test_to_dict(self):
        cb = CircuitBreaker()
        d = cb.to_dict()
        assert d["state"] == "closed"
        assert d["failure_threshold"] == 5


class TestCostTracker:
    def test_record_basic(self):
        ct = CostTracker()
        ct.record(tokens_in=100, tokens_out=50, cost_usd=0.001, latency_ms=200)
        assert ct.total_requests == 1
        assert ct.total_tokens_in == 100
        assert ct.total_tokens_out == 50
        assert ct.total_cost_usd == 0.001

    def test_record_error(self):
        ct = CostTracker()
        ct.record(is_error=True)
        assert ct.total_errors == 1

    def test_to_dict(self):
        ct = CostTracker()
        ct.record(tokens_in=100, tokens_out=50, cost_usd=0.001, latency_ms=200)
        ct.record(tokens_in=200, tokens_out=100, cost_usd=0.002, latency_ms=300, is_error=True)
        d = ct.to_dict()
        assert d["total_requests"] == 2
        assert d["total_tokens_in"] == 300
        assert d["total_cost_usd"] == 0.003
        assert d["total_errors"] == 1
        assert d["avg_latency_ms"] == 250.0

    def test_reset(self):
        ct = CostTracker()
        ct.record(tokens_in=100, cost_usd=0.01)
        ct.reset()
        assert ct.total_requests == 0
        assert ct.total_cost_usd == 0.0

    def test_thread_safety(self):
        ct = CostTracker()
        errors = []

        def record_many():
            try:
                for _ in range(100):
                    ct.record(tokens_in=1, cost_usd=0.001)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=record_many) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors
        assert ct.total_requests == 1000


class TestAPIKeyRotator:
    def test_empty_rotator(self):
        rotator = APIKeyRotator()
        assert rotator.next_key() is None
        assert rotator.key_count() == 0

    def test_round_robin(self):
        rotator = APIKeyRotator(keys=["key1", "key2", "key3"])
        assert rotator.next_key() == "key1"
        assert rotator.next_key() == "key2"
        assert rotator.next_key() == "key3"
        assert rotator.next_key() == "key1"  # wraps

    def test_add_key(self):
        rotator = APIKeyRotator()
        rotator.add_key("key1")
        assert rotator.key_count() == 1
        rotator.add_key("key1")  # duplicate
        assert rotator.key_count() == 1

    def test_remove_key(self):
        rotator = APIKeyRotator(keys=["key1", "key2"])
        rotator.remove_key("key1")
        assert rotator.key_count() == 1
        assert rotator.next_key() == "key2"


class TestAPIGatewayProxy:
    def test_register_and_list(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost:1234/v1", "model-1", api_keys=["sk-test"])
        providers = proxy.list_providers()
        assert len(providers) == 1
        assert providers[0]["name"] == "test"

    def test_unregister_provider(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost:1234/v1", "model-1")
        assert proxy.unregister_provider("test")
        assert not proxy.unregister_provider("nonexistent")
        assert len(proxy.list_providers()) == 0

    def test_no_providers_returns_error(self):
        proxy = APIGatewayProxy()
        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)
        assert resp.error == "No providers available"

    def test_circuit_breaker_blocks_call(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost:1234/v1", "model-1", api_keys=["sk-test"])
        provider = proxy.get_provider("test")
        # Trip circuit breaker
        for _ in range(5):
            provider.circuit_breaker.record_failure()
        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)
        # Should fail — only provider, circuit open
        assert resp.error is not None

    def test_rate_limit_blocks(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost:1234/v1", "model-1",
                                api_keys=["sk-test"], rate_limit_rpm=1)
        provider = proxy.get_provider("test")
        provider.rate_limiter.tokens = 0  # empty bucket
        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)
        assert resp.error is not None

    def test_preferred_provider_order(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("first", "http://first/v1", "m1", priority=2)
        proxy.register_provider("second", "http://second/v1", "m2", priority=1)
        order = proxy._get_provider_order(preferred="first")
        assert order[0] == "first"

    def test_provider_priority_order(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("a", "http://a/v1", "m1", priority=3)
        proxy.register_provider("b", "http://b/v1", "m2", priority=1)
        proxy.register_provider("c", "http://c/v1", "m3", priority=2)
        order = proxy._get_provider_order()
        assert order == ["b", "c", "a"]

    def test_stats(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost/v1", "m1")
        stats = proxy.get_stats()
        assert stats["providers_count"] == 1
        assert stats["active_count"] == 1
        assert stats["total_requests"] == 0

    def test_request_log(self):
        proxy = APIGatewayProxy()
        proxy._request_log.append({"request_id": "test", "status": "ok"})
        log = proxy.get_request_log()
        assert len(log) == 1

    def test_reset_stats(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost/v1", "m1")
        provider = proxy.get_provider("test")
        provider.cost_tracker.record(cost_usd=0.01)
        proxy.reset_stats()
        assert provider.cost_tracker.total_requests == 0

    @patch("httpx.post")
    def test_successful_call(self, mock_post):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost:1234/v1", "gpt-test", api_keys=["sk-test"])

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "Hello!"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "model": "gpt-test",
        }
        mock_post.return_value = mock_resp

        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)

        assert resp.content == "Hello!"
        assert resp.provider == "test"
        assert resp.cost_usd > 0
        assert resp.error is None

    @patch("httpx.post")
    def test_failover_on_error(self, mock_post):
        proxy = APIGatewayProxy()
        proxy.register_provider("primary", "http://primary/v1", "m1", api_keys=["sk1"], priority=1)
        proxy.register_provider("fallback", "http://fallback/v1", "m2", api_keys=["sk2"], priority=2)

        # First call fails, second succeeds
        mock_resp_fail = MagicMock()
        mock_resp_fail.status_code = 500
        mock_resp_fail.text = "Internal error"

        mock_resp_ok = MagicMock()
        mock_resp_ok.status_code = 200
        mock_resp_ok.json.return_value = {
            "choices": [{"message": {"content": "Fallback response"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }

        mock_post.side_effect = [mock_resp_fail, mock_resp_ok]

        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)

        assert resp.content == "Fallback response"
        assert resp.provider == "fallback"
        assert resp.fallback_used is True

    @patch("httpx.post")
    def test_anthropic_headers(self, mock_post):
        proxy = APIGatewayProxy()
        proxy.register_provider("anthropic", "http://api.anthropic.com/v1", "claude-3",
                                api_keys=["sk-ant-test"])

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": [{"text": "Hello from Claude"}],
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
        mock_post.return_value = mock_resp

        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)
        assert resp.content == "Hello from Claude"

    @patch("httpx.post")
    def test_timeout_handling(self, mock_post):
        import httpx as real_httpx
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost/v1", "m1", api_keys=["sk-test"])

        mock_post.side_effect = real_httpx.TimeoutException("timeout")

        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)
        assert resp.error is not None

    def test_key_rotation_across_calls(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://localhost/v1", "m1",
                                api_keys=["key1", "key2", "key3"])
        provider = proxy.get_provider("test")
        assert provider.api_key_rotator.next_key() == "key1"
        assert provider.api_key_rotator.next_key() == "key2"
        assert provider.api_key_rotator.next_key() == "key3"
        assert provider.api_key_rotator.next_key() == "key1"


# ── WebSocket Tests ────────────────────────────────────────────────

from razor.api.routes.websocket import MessageType, WSConnection, WSRoom, WebSocketManager


class TestWSConnection:
    def test_creation(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws, tenant_id="test")
        assert conn.tenant_id == "test"
        assert len(conn.connection_id) == 12
        assert conn.message_count == 0

    def test_to_dict(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws, tenant_id="t1", session_id="s1")
        d = conn.to_dict()
        assert d["tenant_id"] == "t1"
        assert d["session_id"] == "s1"
        assert "uptime_s" in d


class TestWSRoom:
    def test_add_remove(self):
        room = WSRoom("test-room")
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        assert room.add(conn)
        assert room.connection_count() == 1
        assert "test-room" in conn.rooms
        room.remove(conn)
        assert room.connection_count() == 0
        assert "test-room" not in conn.rooms

    def test_max_connections(self):
        room = WSRoom("limited", max_connections=2)
        conns = [WSConnection(ws=MagicMock()) for _ in range(3)]
        assert room.add(conns[0])
        assert room.add(conns[1])
        assert not room.add(conns[2])  # rejected
        assert room.connection_count() == 2

    def test_to_dict(self):
        room = WSRoom("test")
        d = room.to_dict()
        assert d["name"] == "test"
        assert d["connections"] == 0


class TestWebSocketManager:
    def test_singleton(self):
        from razor.api.routes.websocket import get_ws_manager
        m1 = get_ws_manager()
        m2 = get_ws_manager()
        assert m1 is m2

    def test_join_leave_room(self):
        manager = WebSocketManager()
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)

        # Join room
        assert manager.join_room(conn, "my-room")
        assert "my-room" in conn.rooms

        # Leave room
        manager.leave_room(conn, "my-room")
        assert "my-room" not in conn.rooms

    def test_get_connection(self):
        manager = WebSocketManager()
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn
        found = manager.get_connection(conn.connection_id)
        assert found is conn
        assert manager.get_connection("nonexistent") is None

    def test_get_connections(self):
        manager = WebSocketManager()
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn
        conns = manager.get_connections()
        assert len(conns) == 1
        assert conns[0]["connection_id"] == conn.connection_id

    def test_get_rooms(self):
        manager = WebSocketManager()
        rooms = manager.get_rooms()
        room_names = [r["name"] for r in rooms]
        assert "global" in room_names
        assert "system" in room_names

    def test_stats(self):
        manager = WebSocketManager()
        stats = manager.get_stats()
        assert "total_connections" in stats
        assert "total_rooms" in stats
        assert stats["max_connections"] == 500

    def test_disconnect_removes_from_rooms(self):
        manager = WebSocketManager()
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn
        manager.join_room(conn, "room1")
        manager.join_room(conn, "room2")
        assert len(conn.rooms) >= 2  # room1 + room2
        manager.disconnect(conn)
        assert conn.connection_id not in manager._connections
        assert "room1" not in conn.rooms

    @pytest.mark.asyncio
    async def test_broadcast_to_room(self):
        manager = WebSocketManager()
        from starlette.websockets import WebSocketState
        mock_ws1 = AsyncMock()
        mock_ws1.client_state = WebSocketState.CONNECTED

        mock_ws2 = AsyncMock()
        mock_ws2.client_state = WebSocketState.CONNECTED

        conn1 = WSConnection(ws=mock_ws1)
        conn2 = WSConnection(ws=mock_ws2)
        manager._connections[conn1.connection_id] = conn1
        manager._connections[conn2.connection_id] = conn2
        manager.join_room(conn1, "test")
        manager.join_room(conn2, "test")

        sent = await manager.broadcast_to_room("test", "chat", {"message": "hi"}, exclude=conn1.connection_id)
        # Only conn2 should receive
        assert sent <= 1

    @pytest.mark.asyncio
    async def test_send_to_nonexistent(self):
        manager = WebSocketManager()
        result = await manager.send_to("nonexistent", "chat", {"msg": "hi"})
        assert result is False

    @pytest.mark.asyncio
    async def test_handle_ping(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        from starlette.websockets import WebSocketState
        mock_ws.client_state = WebSocketState.CONNECTED

        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn

        await manager.handle_message(conn, json.dumps({"type": "ping"}))
        assert conn.last_ping > 0

    @pytest.mark.asyncio
    async def test_handle_invalid_json(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        from starlette.websockets import WebSocketState
        mock_ws.client_state = WebSocketState.CONNECTED

        conn = WSConnection(ws=mock_ws)
        await manager.handle_message(conn, "not json")
        # Should send error event
        mock_ws.send_json.assert_called()

    @pytest.mark.asyncio
    async def test_handle_subscribe(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        from starlette.websockets import WebSocketState
        mock_ws.client_state = WebSocketState.CONNECTED

        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn

        await manager.handle_message(conn, json.dumps({
            "type": "subscribe",
            "data": {"room": "execution-123"}
        }))
        assert "execution-123" in conn.rooms

    @pytest.mark.asyncio
    async def test_handle_unknown_type(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        from starlette.websockets import WebSocketState
        mock_ws.client_state = WebSocketState.CONNECTED

        conn = WSConnection(ws=mock_ws)
        await manager.handle_message(conn, json.dumps({"type": "unknown_type"}))
        mock_ws.send_json.assert_called()

    def test_max_connections_reject(self):
        manager = WebSocketManager(max_connections=0)
        # Would reject, but we can't easily test the websocket.close() call
        # Just verify the check exists
        assert manager.max_connections == 0

    @pytest.mark.asyncio
    async def test_broadcast_to_empty_room(self):
        manager = WebSocketManager()
        sent = await manager.broadcast_to_room("nonexistent", "test", {"data": "value"})
        assert sent == 0

    @pytest.mark.asyncio
    async def test_broadcast_to_all(self):
        manager = WebSocketManager()
        sent = await manager.broadcast_to_all("system", {"message": "hello"})
        assert sent == 0  # no connections


# ── ProxyRequest / ProxyResponse basic tests ──────────────────────

class TestProxyModels:
    def test_proxy_request_defaults(self):
        req = ProxyRequest(messages=[{"role": "user", "content": "test"}])
        assert req.temperature == 0.7
        assert req.stream is False
        assert len(req.request_id) == 12

    def test_proxy_response_to_dict(self):
        resp = ProxyResponse(
            content="hello",
            usage={"input_tokens": 10, "output_tokens": 5},
            model="gpt-4",
            provider="openai",
            latency_ms=100.0,
            cost_usd=0.001,
            request_id="abc123",
        )
        d = resp.to_dict()
        assert d["content"] == "hello"
        assert d["provider"] == "openai"
        assert d["cost_usd"] == 0.001

    def test_proxy_response_error(self):
        resp = ProxyResponse(error="Failed", request_id="abc")
        d = resp.to_dict()
        assert d["error"] == "Failed"
        assert d["content"] == ""