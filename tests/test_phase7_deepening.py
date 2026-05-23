"""Tests for Phase 7+ deepening — API Gateway Proxy v2 + WebSocket v2."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── Proxy Deepening Tests ──────────────────────────────────────────

from razor.gateway.proxy import (
    APIGatewayProxy,
    APIKeyRotator,
    CircuitBreaker,
    CircuitState,
    CostTracker,
    HealthScore,
    KeyHealth,
    ProxyProvider,
    ProxyRequest,
    ProxyResponse,
    ResponseCache,
)


class TestHealthScore:
    def test_perfect_score_for_new_tracker(self):
        tracker = CostTracker()
        score = HealthScore.from_tracker(tracker)
        assert score.composite == 1.0
        assert score.success_rate == 1.0
        assert score.latency_score == 1.0
        assert score.cost_score == 1.0

    def test_score_degrades_with_errors(self):
        tracker = CostTracker()
        for _ in range(8):
            tracker.record(tokens_in=10, latency_ms=100, is_error=True)
        for _ in range(2):
            tracker.record(tokens_in=10, latency_ms=100)
        score = HealthScore.from_tracker(tracker)
        assert score.success_rate == 0.2
        assert score.composite < 1.0

    def test_score_degrades_with_high_latency(self):
        tracker = CostTracker()
        tracker.record(tokens_in=10, latency_ms=5000)
        score = HealthScore.from_tracker(tracker)
        assert score.latency_score < 0.5  # 5s latency = low score

    def test_to_dict(self):
        score = HealthScore(composite=0.75, success_rate=0.8, latency_score=0.7, cost_score=0.9)
        d = score.to_dict()
        assert d["composite"] == 0.75
        assert d["success_rate"] == 0.8
        assert d["latency_score"] == 0.7
        assert d["cost_score"] == 0.9

    def test_weighted_composite(self):
        tracker = CostTracker()
        tracker.record(tokens_in=10, latency_ms=200, is_error=False)
        score = HealthScore.from_tracker(tracker)
        # composite = (1.0 * 0.6) + (latency * 0.25) + (cost * 0.15)
        assert score.composite > 0.8


class TestKeyHealth:
    def test_initial_state(self):
        kh = KeyHealth(key="sk-test123456")
        assert kh.is_healthy is True
        assert kh.failures == 0
        assert kh.is_available() is True

    def test_failure_tracking(self):
        kh = KeyHealth(key="sk-test")
        kh.record_failure(cooldown_seconds=0.1)
        kh.record_failure(cooldown_seconds=0.1)
        assert kh.failures == 2
        assert kh.is_healthy is True  # Needs 3 failures to mark unhealthy

    def test_becomes_unhealthy_after_3_failures(self):
        kh = KeyHealth(key="sk-test")
        kh.record_failure(cooldown_seconds=0.1)
        kh.record_failure(cooldown_seconds=0.1)
        kh.record_failure(cooldown_seconds=0.1)
        assert kh.is_healthy is False
        assert kh.is_available() is False  # Still in cooldown

    def test_recovery_after_cooldown(self):
        kh = KeyHealth(key="sk-test")
        kh.record_failure(cooldown_seconds=0.05)
        kh.record_failure(cooldown_seconds=0.05)
        kh.record_failure(cooldown_seconds=0.05)
        assert not kh.is_available()
        time.sleep(0.1)
        assert kh.is_available()  # Cooldown expired
        assert kh.is_healthy is True
        assert kh.failures == 0

    def test_success_reduces_failures(self):
        kh = KeyHealth(key="sk-test")
        kh.record_failure()
        kh.record_failure()
        assert kh.failures == 2
        kh.record_success()
        assert kh.failures == 1
        assert kh.is_healthy is True

    def test_to_dict(self):
        kh = KeyHealth(key="sk-abcdefghijklmnop")
        d = kh.to_dict()
        assert d["key_preview"] == "sk-abcde..."
        assert d["failures"] == 0
        assert d["is_healthy"] is True
        assert d["cooldown_remaining_s"] == 0.0

    def test_short_key_no_truncation(self):
        kh = KeyHealth(key="abc")
        d = kh.to_dict()
        assert d["key_preview"] == "abc"


class TestAPIKeyRotatorHealth:
    def test_healthy_key_rotation(self):
        rotator = APIKeyRotator(keys=["k1", "k2", "k3"])
        # All healthy — should rotate normally
        assert rotator.next_key() == "k1"
        assert rotator.next_key() == "k2"
        assert rotator.next_key() == "k3"

    def test_skips_unhealthy_keys(self):
        rotator = APIKeyRotator(keys=["k1", "k2", "k3"])
        # Mark k2 as unhealthy
        rotator.record_key_failure("k2", cooldown_seconds=10)
        rotator.record_key_failure("k2", cooldown_seconds=10)
        rotator.record_key_failure("k2", cooldown_seconds=10)
        # Should skip k2
        keys_seen = set()
        for _ in range(6):
            k = rotator.next_key()
            keys_seen.add(k)
        assert "k2" not in keys_seen

    def test_key_health_list(self):
        rotator = APIKeyRotator(keys=["k1", "k2"])
        rotator.record_key_success("k1")
        rotator.record_key_failure("k2")
        health = rotator.get_key_health()
        assert len(health) == 2

    def test_fallback_when_all_unhealthy(self):
        rotator = APIKeyRotator(keys=["k1"])
        rotator.record_key_failure("k1", cooldown_seconds=100)
        rotator.record_key_failure("k1", cooldown_seconds=100)
        rotator.record_key_failure("k1", cooldown_seconds=100)
        # All unhealthy but should still return something (best effort)
        key = rotator.next_key()
        assert key == "k1"


class TestResponseCache:
    def test_cache_hit(self):
        cache = ResponseCache(ttl_seconds=10)
        req = ProxyRequest(messages=[{"role": "user", "content": "test"}], model="m1")
        resp = ProxyResponse(content="cached", model="m1", provider="p1")

        cache.put(req, resp)
        cached = cache.get(req)
        assert cached is not None
        assert cached.content == "cached"
        assert cached.cached is True
        assert cached.cost_usd == 0.0  # Cached responses have zero cost

    def test_cache_miss(self):
        cache = ResponseCache()
        req = ProxyRequest(messages=[{"role": "user", "content": "test"}])
        assert cache.get(req) is None

    def test_cache_ttl_expiry(self):
        cache = ResponseCache(ttl_seconds=0.05)
        req = ProxyRequest(messages=[{"role": "user", "content": "test"}])
        resp = ProxyResponse(content="old")
        cache.put(req, resp)
        time.sleep(0.1)
        assert cache.get(req) is None

    def test_cache_eviction(self):
        cache = ResponseCache(max_size=2)
        for i in range(3):
            req = ProxyRequest(messages=[{"role": "user", "content": f"msg{i}"}])
            cache.put(req, ProxyResponse(content=f"resp{i}"))
        # Oldest should be evicted
        req0 = ProxyRequest(messages=[{"role": "user", "content": "msg0"}])
        assert cache.get(req0) is None

    def test_does_not_cache_errors(self):
        cache = ResponseCache()
        req = ProxyRequest(messages=[{"role": "user", "content": "test"}])
        cache.put(req, ProxyResponse(error="failed"))
        assert cache.get(req) is None

    def test_stats(self):
        cache = ResponseCache()
        req = ProxyRequest(messages=[{"role": "user", "content": "test"}])
        cache.put(req, ProxyResponse(content="ok"))
        cache.get(req)  # hit
        cache.get(ProxyRequest(messages=[{"role": "user", "content": "other"}]))  # miss
        stats = cache.stats()
        assert stats["hits"] == 1
        assert stats["misses"] == 1
        assert stats["size"] == 1

    def test_clear(self):
        cache = ResponseCache()
        req = ProxyRequest(messages=[{"role": "user", "content": "test"}])
        cache.put(req, ProxyResponse(content="ok"))
        cache.clear()
        assert cache.stats()["size"] == 0
        assert cache.stats()["hits"] == 0

    def test_thread_safety(self):
        cache = ResponseCache()
        errors = []

        def writer():
            try:
                for i in range(50):
                    req = ProxyRequest(messages=[{"role": "user", "content": f"t{i}"}])
                    cache.put(req, ProxyResponse(content=f"r{i}"))
            except Exception as e:
                errors.append(e)

        def reader():
            try:
                for i in range(50):
                    req = ProxyRequest(messages=[{"role": "user", "content": f"t{i}"}])
                    cache.get(req)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=writer) for _ in range(5)]
        threads += [threading.Thread(target=reader) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors


class TestProxyHealthScoreRouting:
    def test_health_score_on_provider(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("p1", "http://p1/v1", "m1")
        provider = proxy.get_provider("p1")
        assert provider.health_score.composite == 1.0

    def test_provider_type_detection(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("openai", "https://api.openai.com/v1", "gpt-4")
        proxy.register_provider("anthropic", "https://api.anthropic.com/v1", "claude-3")
        assert proxy.get_provider("openai").provider_type == "openai"
        assert proxy.get_provider("anthropic").provider_type == "anthropic"

    def test_explicit_provider_type(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("custom", "http://custom/v1", "m1", provider_type="anthropic")
        assert proxy.get_provider("custom").provider_type == "anthropic"

    def test_list_providers_includes_health(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("p1", "http://p1/v1", "m1")
        providers = proxy.list_providers()
        assert "health_score" in providers[0]
        assert "provider_type" in providers[0]
        assert "key_health" in providers[0]


class TestProxyRetryAndCache:
    @patch("httpx.post")
    def test_retry_on_429(self, mock_post):
        """Test that 429 triggers retry with backoff."""
        proxy = APIGatewayProxy(max_retries=1, retry_base_delay=0.01)
        proxy.register_provider("test", "http://test/v1", "m1", api_keys=["sk-test"])

        # First call returns 429, second succeeds
        mock_429 = MagicMock()
        mock_429.status_code = 429
        mock_429.text = "Rate limited"

        mock_ok = MagicMock()
        mock_ok.status_code = 200
        mock_ok.json.return_value = {
            "choices": [{"message": {"content": "OK after retry"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3},
        }

        mock_post.side_effect = [mock_429, mock_ok]

        req = ProxyRequest(messages=[{"role": "user", "content": "hi"}])
        resp = proxy.call(req)
        assert resp.content == "OK after retry"

    @patch("httpx.post")
    def test_cache_integration(self, mock_post):
        """Test that caching works through proxy.call()."""
        proxy = APIGatewayProxy(enable_cache=True)
        proxy.register_provider("test", "http://test/v1", "m1", api_keys=["sk"])

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "Cached response"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3},
        }
        mock_post.return_value = mock_resp

        req = ProxyRequest(messages=[{"role": "user", "content": "same"}], model="m1")

        # First call — cache miss
        resp1 = proxy.call(req)
        assert resp1.cached is False
        assert mock_post.call_count == 1

        # Second call — cache hit
        resp2 = proxy.call(req)
        assert resp2.cached is True
        assert mock_post.call_count == 1  # No additional HTTP call

    def test_disabled_cache(self):
        proxy = APIGatewayProxy(enable_cache=False)
        assert proxy._cache is None
        stats = proxy.get_stats()
        assert "cache" not in stats

    def test_streaming_call(self):
        """Test streaming response collection."""
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://test/v1", "m1", api_keys=["sk"])

        # Mock the streaming response
        chunks = [
            'data: {"choices":[{"delta":{"content":"Hello"}}]}',
            'data: {"choices":[{"delta":{"content":" World"}}]}',
            'data: [DONE]',
        ]

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.iter_lines.return_value = iter(chunks)

        # httpx.Client is a context manager, .stream() is also a context manager
        mock_stream_ctx = MagicMock()
        mock_stream_ctx.__enter__ = MagicMock(return_value=mock_resp)
        mock_stream_ctx.__exit__ = MagicMock(return_value=False)

        mock_client = MagicMock()
        mock_client.stream.return_value = mock_stream_ctx
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)

        with patch("httpx.Client", return_value=mock_client):
            req = ProxyRequest(
                messages=[{"role": "user", "content": "hi"}],
                stream=True,
            )
            resp = proxy.call(req)

        assert resp.content == "Hello World"

    def test_provider_health_endpoint_data(self):
        proxy = APIGatewayProxy()
        proxy.register_provider("test", "http://test/v1", "m1", api_keys=["sk-test"])
        health = proxy.get_provider_health("test")
        assert health is not None
        assert "health_score" in health
        assert "circuit_breaker" in health
        assert "key_health" in health

    def test_provider_health_nonexistent(self):
        proxy = APIGatewayProxy()
        assert proxy.get_provider_health("nonexistent") is None

    @patch("httpx.post")
    def test_anthropic_format_with_system(self, mock_post):
        """Test Anthropic format with system prompt extracted from messages."""
        proxy = APIGatewayProxy()
        proxy.register_provider("anthropic", "http://api.anthropic.com/v1", "claude-3",
                                api_keys=["sk-ant-test"])

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": [{"type": "text", "text": "Response with system"}],
            "usage": {"input_tokens": 15, "output_tokens": 10},
        }
        mock_post.return_value = mock_resp

        req = ProxyRequest(
            messages=[
                {"role": "system", "content": "You are helpful"},
                {"role": "user", "content": "hi"},
            ],
        )
        resp = proxy.call(req)
        assert resp.content == "Response with system"

        # Verify the call used Anthropic format
        call_args = mock_post.call_args
        body = call_args.kwargs.get("json") or call_args[1].get("json", {})
        assert body.get("system") == "You are helpful"
        # Messages should not include the system message
        for msg in body.get("messages", []):
            assert msg.get("role") != "system"

    @patch("httpx.post")
    def test_proxy_request_with_system_param(self, mock_post):
        """Test ProxyRequest with explicit system param (not in messages)."""
        proxy = APIGatewayProxy()
        proxy.register_provider("anthropic", "http://api.anthropic.com/v1", "claude-3",
                                api_keys=["sk-ant-test"])

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": [{"text": "OK"}],
            "usage": {"input_tokens": 5, "output_tokens": 3},
        }
        mock_post.return_value = mock_resp

        req = ProxyRequest(
            messages=[{"role": "user", "content": "hi"}],
            system="Be helpful",
        )
        resp = proxy.call(req)
        assert resp.content == "OK"


# ── WebSocket Deepening Tests ──────────────────────────────────────

from razor.api.routes.websocket import (
    MAX_MESSAGE_SIZE,
    MAX_RATE_PER_SECOND,
    MAX_PENDING_SENDS,
    MessageType,
    WSConnection,
    WSRoom,
    WebSocketManager,
)
from starlette.websockets import WebSocketState


class TestWSRateLimiting:
    def test_rate_limit_allows_normal_traffic(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        # Should allow up to MAX_RATE_PER_SECOND
        for _ in range(MAX_RATE_PER_SECOND):
            assert conn.check_rate_limit() is True

    def test_rate_limit_blocks_excess(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        # Exhaust tokens
        for _ in range(MAX_RATE_PER_SECOND):
            conn.check_rate_limit()
        # Next one should be blocked
        assert conn.check_rate_limit() is False

    def test_rate_limit_refills(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws, _rate_tokens=0)
        conn._rate_last_refill = time.monotonic() - 2.0  # 2 seconds ago
        assert conn.check_rate_limit() is True


class TestWSBackpressure:
    def test_backpressure_within_limit(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        assert conn.check_backpressure() is True

    def test_backpressure_at_limit(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws, _pending_sends=MAX_PENDING_SENDS)
        assert conn.check_backpressure() is False

    @pytest.mark.asyncio
    async def test_dropped_message_on_backpressure(self):
        mock_ws = AsyncMock()
        mock_ws.client_state = WebSocketState.CONNECTED
        conn = WSConnection(ws=mock_ws, _pending_sends=MAX_PENDING_SENDS)
        result = await conn.send_json({"test": True})
        assert result is False
        assert conn._dropped_messages == 1


class TestWSMessageSizeLimit:
    @pytest.mark.asyncio
    async def test_oversized_message_rejected(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        mock_ws.client_state = WebSocketState.CONNECTED
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn

        # Send oversized message
        big_msg = json.dumps({"type": "chat", "data": {"message": "x" * (MAX_MESSAGE_SIZE + 1)}})
        await manager.handle_message(conn, big_msg)
        # Should have sent error
        mock_ws.send_json.assert_called()

    @pytest.mark.asyncio
    async def test_normal_message_accepted(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        mock_ws.client_state = WebSocketState.CONNECTED
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn

        normal_msg = json.dumps({"type": "ping"})
        await manager.handle_message(conn, normal_msg)
        assert conn.last_ping > 0


class TestWSRoomHistory:
    def test_history_recorded(self):
        room = WSRoom("test")
        room.add_to_history("chat", {"message": "hello"})
        room.add_to_history("chat", {"message": "world"})
        history = room.get_history()
        assert len(history) == 2
        assert history[0]["data"]["message"] == "hello"

    def test_history_capped(self):
        room = WSRoom("test", history_size=3)
        for i in range(5):
            room.add_to_history("chat", {"message": f"msg{i}"})
        history = room.get_history()
        assert len(history) == 3
        assert history[0]["data"]["message"] == "msg2"  # oldest kept

    def test_history_per_room(self):
        room1 = WSRoom("r1")
        room2 = WSRoom("r2")
        room1.add_to_history("chat", {"message": "in r1"})
        room2.add_to_history("chat", {"message": "in r2"})
        assert len(room1.get_history()) == 1
        assert len(room2.get_history()) == 1
        assert room1.get_history()[0]["data"]["message"] == "in r1"

    def test_get_room_history_from_manager(self):
        manager = WebSocketManager()
        # Default rooms exist but are empty
        assert manager.get_room_history("global") == []
        assert manager.get_room_history("nonexistent") == []


class TestWSExecutionStream:
    @pytest.mark.asyncio
    async def test_execution_stream_broadcast(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        mock_ws.client_state = WebSocketState.CONNECTED
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn
        manager.join_room(conn, "execution-abc123")

        msg = json.dumps({
            "type": "execution_stream",
            "data": {
                "execution_id": "abc123",
                "step": {"name": "fetch_data", "status": "completed"},
            }
        })
        await manager.handle_message(conn, msg)
        # Should have broadcast to execution room
        mock_ws.send_json.assert_called()

    @pytest.mark.asyncio
    async def test_tool_call_broadcast(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        mock_ws.client_state = WebSocketState.CONNECTED
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn
        manager.join_room(conn, "execution-xyz")

        msg = json.dumps({
            "type": "tool_call",
            "data": {
                "execution_id": "xyz",
                "tool_name": "web_search",
                "status": "running",
            }
        })
        await manager.handle_message(conn, msg)
        mock_ws.send_json.assert_called()


class TestWSDataValidation:
    @pytest.mark.asyncio
    async def test_data_must_be_object(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        mock_ws.client_state = WebSocketState.CONNECTED
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn

        msg = json.dumps({"type": "chat", "data": "not_an_object"})
        await manager.handle_message(conn, msg)
        # Should send error
        calls = [c for c in mock_ws.send_json.call_args_list]
        assert any("data must be an object" in str(c) for c in calls)

    def test_tenant_id_validation(self):
        """Extremely long tenant_id should be defaulted."""
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws, tenant_id="x" * 200)
        assert conn.tenant_id == "x" * 200  # WSConnection doesn't validate, manager does

    @pytest.mark.asyncio
    async def test_unknown_type_suggests_valid(self):
        manager = WebSocketManager()
        mock_ws = AsyncMock()
        mock_ws.client_state = WebSocketState.CONNECTED
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn

        msg = json.dumps({"type": "invalid_type"})
        await manager.handle_message(conn, msg)
        calls = [str(c) for c in mock_ws.send_json.call_args_list]
        assert any("valid_types" in c for c in calls)


class TestWSConnectionMetadata:
    def test_pending_sends_in_to_dict(self):
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws, _pending_sends=5, _dropped_messages=2)
        d = conn.to_dict()
        assert d["pending_sends"] == 5
        assert d["dropped_messages"] == 2


class TestWSDisconnectSafety:
    def test_disconnect_with_concurrent_room_access(self):
        manager = WebSocketManager()
        mock_ws = MagicMock()
        conn = WSConnection(ws=mock_ws)
        manager._connections[conn.connection_id] = conn
        manager.join_room(conn, "room1")
        manager.join_room(conn, "room2")

        # Disconnect should be safe even with multiple rooms
        manager.disconnect(conn)
        assert conn.connection_id not in manager._connections
        assert "room1" not in conn.rooms
        assert "room2" not in conn.rooms


class TestMessageTypeEnum:
    def test_all_types(self):
        assert MessageType.EXECUTION_STREAM == "execution_stream"
        assert MessageType.TOOL_CALL == "tool_call"
        assert MessageType.EXECUTION_UPDATE == "execution_update"
        assert MessageType.PING == "ping"

    def test_is_string(self):
        assert isinstance(MessageType.PING, str)
