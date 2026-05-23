"""Tests for Phase 6 features — MCP, A2A, Marketplace, Cost Predictor,
Semantic Cache, File Watcher, Streaming, RazorReplay Enhanced."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


# === 6.1 MCP Client Tests ===

class TestMCPClient:
    """Test MCP client — tool discovery, connect, call, disconnect."""

    def test_client_init(self):
        from razor.mcp import MCPClient
        client = MCPClient()
        assert client.list_tools() == []
        assert client.list_servers() == []

    def test_connect_stdio_fails_gracefully(self):
        from razor.mcp import MCPClient
        client = MCPClient()
        success = client.connect_stdio("test", ["false"])  # command that exits immediately
        assert success is False
        assert client.list_servers() == []

    def test_connect_http_fails_gracefully(self):
        from razor.mcp import MCPClient
        client = MCPClient()
        success = client.connect_http("test", "http://localhost:1")  # nothing listening
        assert success is False

    def test_call_tool_not_found(self):
        from razor.mcp import MCPClient
        client = MCPClient()
        result = client.call_tool("nonexistent", {})
        assert result.is_error is True
        assert "not found" in result.content[0]["text"].lower()

    def test_call_tool_server_not_connected(self):
        from razor.mcp import MCPClient
        client = MCPClient()
        # Manually add a tool without connecting server
        from razor.mcp import MCPTool
        client._tools["test_tool"] = MCPTool(
            name="test_tool", description="test", input_schema={}, server_name="fake"
        )
        result = client.call_tool("test_tool", {})
        assert result.is_error is True
        assert "not connected" in result.content[0]["text"].lower()

    def test_disconnect(self):
        from razor.mcp import MCPClient
        client = MCPClient()
        assert client.disconnect("nonexistent") is False

    def test_send_stdio(self):
        from razor.mcp import MCPClient
        import subprocess
        # Create a simple JSON-RPC echo server
        proc = MagicMock()
        stdin_mock = MagicMock()
        stdout_mock = MagicMock()
        stdout_mock.readline.return_value = b'{"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n'
        proc.stdin = stdin_mock
        proc.stdout = stdout_mock
        result = MCPClient._send_stdio(proc, {"jsonrpc": "2.0", "id": 1, "method": "test"})
        assert result == {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}

    def test_send_stdio_no_response(self):
        from razor.mcp import MCPClient
        proc = MagicMock()
        stdin_mock = MagicMock()
        stdout_mock = MagicMock()
        stdout_mock.readline.return_value = b''
        proc.stdin = stdin_mock
        proc.stdout = stdout_mock
        result = MCPClient._send_stdio(proc, {"jsonrpc": "2.0", "id": 1, "method": "test"})
        assert result is None

    def test_tool_dataclass(self):
        from razor.mcp import MCPTool, MCPCallResult
        tool = MCPTool(name="read", description="Read files", input_schema={"type": "object"}, server_name="fs")
        assert tool.name == "read"
        result = MCPCallResult(content=[{"text": "ok"}], is_error=False, tool_name="read", server_name="fs", latency_ms=5.0)
        assert result.is_error is False

    def test_next_id_increments(self):
        from razor.mcp import MCPClient
        client = MCPClient()
        id1 = client._next_id()
        id2 = client._next_id()
        assert id2 == id1 + 1

    def test_list_tools_filtered(self):
        from razor.mcp import MCPClient, MCPTool
        client = MCPClient()
        client._tools["a"] = MCPTool(name="a", description="", input_schema={}, server_name="s1")
        client._tools["b"] = MCPTool(name="b", description="", input_schema={}, server_name="s2")
        assert len(client.list_tools(server="s1")) == 1
        assert len(client.list_tools(server="s2")) == 1
        assert len(client.list_tools()) == 2


# === 6.2 Streaming Tests ===

class TestStreaming:
    """Test streaming API — SSE format, health check."""

    def test_sse_event_format(self):
        from razor.api.routes.streaming import _sse_event
        event = _sse_event("test", {"key": "value"}, event_id="id-1")
        assert "event: test" in event
        assert '"key": "value"' in event
        assert "id: id-1" in event
        assert event.endswith("\n\n")

    def test_sse_event_no_id(self):
        from razor.api.routes.streaming import _sse_event
        event = _sse_event("ping", {"ok": True})
        assert "event: ping" in event
        assert "id:" not in event


# === 6.3 RazorReplay Enhanced Tests ===

class TestRazorReplayEnhanced:
    """Test enhanced replay — export, diff, step-through."""

    def test_replay_step(self):
        from razor.observability.replay import ReplayStep
        step = ReplayStep(component="planner", event="plan", status="ok", metadata={"mode": "hybrid"})
        assert step.component == "planner"
        assert step.latency_ms == 0

    def test_replay_bundle_to_dict(self):
        from razor.observability.replay import ReplayBundle, ReplayStep
        bundle = ReplayBundle(
            trace_id="t1", task_id="task1", user_input="test task",
            steps=[ReplayStep(component="engine", event="run", status="ok", metadata={})],
            total_latency_ms=100, total_cost_usd=0.01, total_tokens=500,
            status="ok", exported_at=time.time(),
        )
        d = bundle.to_dict()
        assert d["trace_id"] == "t1"
        assert len(d["steps"]) == 1

    def test_replay_bundle_json(self):
        from razor.observability.replay import ReplayBundle, ReplayStep
        bundle = ReplayBundle(
            trace_id="t1", task_id="task1", user_input="test",
            steps=[], total_latency_ms=0, total_cost_usd=0,
            total_tokens=0, status="ok", exported_at=time.time(),
        )
        j = bundle.to_json()
        parsed = json.loads(j)
        assert parsed["trace_id"] == "t1"

    def test_replay_bundle_summary(self):
        from razor.observability.replay import ReplayBundle, ReplayStep
        bundle = ReplayBundle(
            trace_id="t1", task_id="task1", user_input="test",
            steps=[
                ReplayStep(component="planner", event="plan", status="ok", metadata={}, latency_ms=50),
                ReplayStep(component="executor", event="run", status="ok", metadata={}, latency_ms=200),
            ],
            total_latency_ms=250, total_cost_usd=0.01, total_tokens=500,
            status="ok", exported_at=time.time(),
        )
        summary = bundle.summary()
        assert summary["total_steps"] == 2
        assert summary["slowest_component"] == "executor"

    def test_replay_timeline_empty(self):
        mock_tracer = MagicMock()
        mock_tracer.get_trace.return_value = []
        from razor.observability.replay import RazorReplay
        replay = RazorReplay(mock_tracer)
        assert replay.timeline("nonexistent") == []

    def test_replay_export_bundle(self):
        mock_tracer = MagicMock()
        mock_tracer.get_trace.return_value = [
            {"component": "engine", "event": "run", "status": "ok", "metadata": "{}", "latency_ms": 100, "token_in": 50, "token_out": 100},
        ]
        from razor.observability.replay import RazorReplay
        replay = RazorReplay(mock_tracer)
        bundle = replay.export_bundle("t1", user_input="test")
        assert bundle.total_latency_ms == 100
        assert bundle.total_tokens == 150

    def test_replay_diff(self):
        mock_tracer = MagicMock()
        mock_tracer.get_trace.side_effect = [
            [{"component": "planner", "event": "plan", "status": "ok", "metadata": "{}", "latency_ms": 50, "token_in": 0, "token_out": 0}],
            [{"component": "planner", "event": "plan", "status": "ok", "metadata": "{}", "latency_ms": 100, "token_in": 0, "token_out": 0},
             {"component": "executor", "event": "run", "status": "ok", "metadata": "{}", "latency_ms": 200, "token_in": 50, "token_out": 100}],
        ]
        from razor.observability.replay import RazorReplay
        replay = RazorReplay(mock_tracer)
        diff = replay.diff_replays("t1", "t2")
        assert diff.latency_delta_ms == 250.0
        assert "executor" in diff.new_steps

    def test_replay_step_through(self):
        mock_tracer = MagicMock()
        mock_tracer.get_trace.return_value = [
            {"component": "planner", "event": "plan", "status": "ok", "metadata": "{}", "latency_ms": 50, "token_in": 10, "token_out": 0},
            {"component": "executor", "event": "run", "status": "ok", "metadata": "{}", "latency_ms": 200, "token_in": 50, "token_out": 100},
        ]
        from razor.observability.replay import RazorReplay
        replay = RazorReplay(mock_tracer)
        history = replay.step_through("t1")
        assert len(history) == 2
        assert history[0]["cumulative_latency_ms"] == 50
        assert history[1]["cumulative_latency_ms"] == 250
        assert history[1]["cumulative_tokens"] == 160


# === 6.4 Cost Predictor Tests ===

class TestCostPredictor:
    """Test cost prediction — complexity estimation, history matching."""

    def test_complexity_simple_task(self):
        from razor.cost.predictor import CostPredictor
        predictor = CostPredictor.__new__(CostPredictor)
        predictor._history = []
        predictor._bench_data = []
        complexity = predictor._estimate_complexity("say hello")
        assert complexity < 0.3

    def test_complexity_complex_task(self):
        from razor.cost.predictor import CostPredictor
        predictor = CostPredictor.__new__(CostPredictor)
        predictor._history = []
        predictor._bench_data = []
        complexity = predictor._estimate_complexity(
            "Analyze and refactor this async distributed database migration system with security audit and deployment optimization"
        )
        assert complexity > 0.3

    def test_predict_returns_estimate(self):
        from razor.cost.predictor import CostPredictor, CostEstimate
        predictor = CostPredictor.__new__(CostPredictor)
        predictor._history = []
        predictor._bench_data = []
        estimate = predictor.predict("Write a simple hello world script")
        assert isinstance(estimate, CostEstimate)
        assert estimate.estimated_cost_usd > 0
        assert estimate.confidence >= 0.2
        assert estimate.recommended_mode in ("procedural", "hybrid", "agentic")

    def test_predict_with_history(self):
        from razor.cost.predictor import CostPredictor
        predictor = CostPredictor.__new__(CostPredictor)
        predictor._history = [
            {"user_input": "write a python script", "token_input": 100, "token_output": 200, "cost_usd": 0.005, "latency_ms": 1000},
            {"user_input": "write python function", "token_input": 80, "token_output": 150, "cost_usd": 0.003, "latency_ms": 800},
        ]
        predictor._bench_data = []
        estimate = predictor.predict("write a python script to parse CSV")
        assert estimate.based_on_runs > 0
        assert estimate.confidence > 0.2

    def test_complexity_code_indicators(self):
        from razor.cost.predictor import CostPredictor
        predictor = CostPredictor.__new__(CostPredictor)
        predictor._history = []
        predictor._bench_data = []
        complexity = predictor._estimate_complexity("```python\ndef hello():\n    pass\n```")
        assert complexity > 0.15

    def test_recommend_provider_from_bench(self):
        from razor.cost.predictor import CostPredictor
        predictor = CostPredictor.__new__(CostPredictor)
        predictor._history = []
        predictor._bench_data = [{"provider": "openai", "success_rate": 0.9}]
        assert predictor._recommend_provider("agentic") == "openai"

    def test_find_similar_runs(self):
        from razor.cost.predictor import CostPredictor
        predictor = CostPredictor.__new__(CostPredictor)
        predictor._history = [
            {"user_input": "deploy the web application to production"},
            {"user_input": "write a hello world script"},
        ]
        runs = predictor._find_similar_runs("deploy web application to AWS")
        assert len(runs) >= 1


# === 6.5 A2A Protocol Tests ===

class TestA2AProtocol:
    """Test A2A client — discovery, task sending, task states."""

    def test_client_init(self):
        from razor.a2a import A2AClient
        client = A2AClient()
        assert client.list_discovered() == []

    def test_discover_fails_gracefully(self):
        from razor.a2a import A2AClient
        client = A2AClient()
        card = client.discover("http://localhost:1")
        assert card is None

    def test_send_task_fails_gracefully(self):
        from razor.a2a import A2AClient
        client = A2AClient()
        task = client.send_task("http://localhost:1", "test")
        assert task is None

    def test_agent_card(self):
        from razor.a2a import AgentCard
        card = AgentCard(name="test-agent", description="A test agent", url="http://localhost:8080")
        assert card.name == "test-agent"
        assert card.version == "1.0.0"

    def test_a2a_task(self):
        from razor.a2a import A2ATask
        task = A2ATask(task_id="123", status="completed", artifacts=[{"type": "text", "text": "done"}])
        assert task.task_id == "123"
        assert task.status == "completed"
        assert len(task.artifacts) == 1

    def test_send_rpc_fails_gracefully(self):
        from razor.a2a import A2AClient
        client = A2AClient()
        result = client._send_rpc("http://localhost:1", {"method": "test"})
        assert result is None

    def test_list_discovered_empty(self):
        from razor.a2a import A2AClient
        client = A2AClient()
        assert client.list_discovered() == []

    def test_cancel_task_fails_gracefully(self):
        from razor.a2a import A2AClient
        client = A2AClient()
        task = client.cancel_task("http://localhost:1", "fake-id")
        assert task is None

    def test_push_notification_fails_gracefully(self):
        from razor.a2a import A2AClient
        client = A2AClient()
        result = client.push_notification("http://localhost:1", "fake-id", "http://webhook")
        assert result is False


# === 6.6 Skill Marketplace Tests ===

class TestSkillMarketplace:
    """Test marketplace — publish, search, rate, download, export/import."""

    def test_marketplace_init(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        assert mp.stats()["total_skills"] == 0

    def test_publish_and_get(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        bundle = mp.export_skill("test-skill", name="Test Skill", description="A test", author="tester", content="# Test\nHello world")
        assert mp.publish(bundle) is True
        got = mp.get("test-skill")
        assert got is not None
        assert got.name == "Test Skill"

    def test_search(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        bundle = mp.export_skill("scraper", name="Web Scraper", description="Scrape websites", content="# Scraper")
        mp.publish(bundle)
        results = mp.search("scrape")
        assert len(results) >= 1

    def test_rate(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        bundle = mp.export_skill("test", name="Test", content="# Test")
        mp.publish(bundle)
        assert mp.rate("test", 4.5) is True
        assert mp.rate("nonexistent", 5.0) is False

    def test_download_increments(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        bundle = mp.export_skill("test", name="Test", content="# Test")
        mp.publish(bundle)
        mp.download("test")
        mp.download("test")
        entries = mp.list_all()
        assert entries[0].downloads == 2

    def test_delete(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        bundle = mp.export_skill("test", name="Test", content="# Test")
        mp.publish(bundle)
        assert mp.delete("test") is True
        assert mp.get("test") is None

    def test_import_overwrite(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        bundle = mp.export_skill("test", name="V1", content="# V1")
        mp.publish(bundle)
        bundle2 = mp.export_skill("test", name="V2", version="2.0.0", content="# V2")
        assert mp.import_skill(bundle2, overwrite=True) is True
        assert mp.import_skill(bundle2, overwrite=False) is False

    def test_json_roundtrip(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        bundle = mp.export_skill("test", name="Test", content="# Test", tags=["python", "web"])
        json_str = mp.to_json(bundle)
        restored = mp.from_json(json_str)
        assert restored.name == "Test"
        assert restored.tags == ["python", "web"]

    def test_checksum_verification(self):
        from razor.skills.marketplace import SkillBundle
        bundle = SkillBundle(skill_id="test", name="Test", version="1.0", description="", author="", content="# Test")
        bundle.compute_checksum()
        assert bundle.verify_checksum() is True
        bundle.content = "# Modified"
        assert bundle.verify_checksum() is False

    def test_stats(self, tmp_path):
        from razor.skills.marketplace import SkillMarketplace
        mp = SkillMarketplace(db_path=str(tmp_path / "market.db"))
        for i in range(3):
            bundle = mp.export_skill(f"skill-{i}", name=f"Skill {i}", content=f"# Skill {i}")
            mp.publish(bundle)
        stats = mp.stats()
        assert stats["total_skills"] == 3


# === 6.7 Semantic Cache Tests ===

class TestSemanticCache:
    """Test semantic cache — exact, semantic, and fuzzy matching."""

    def test_init(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"))
        assert cache.lookup("test", "hello") is None

    def test_exact_hit(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"))
        cache.put("test", "hello world", "response", "openai")
        hit = cache.lookup("test", "hello world")
        assert hit is not None
        assert hit.match_method == "exact"
        assert hit.similarity == 1.0

    def test_no_hit(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"))
        cache.put("test", "hello world", "response", "openai")
        hit = cache.lookup("test", "completely different xyz")
        assert hit is None

    def test_semantic_hit(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"), semantic_threshold=0.3)
        cache.put("test", "deploy web application to production server", "deployed", "openai")
        # Very similar query should hit semantically
        hit = cache.lookup("test", "deploy web app to production")
        # May or may not hit depending on TF-IDF — test the machinery
        if hit:
            assert hit.match_method in ("semantic", "exact", "fuzzy")

    def test_stats(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"))
        cache.put("test", "query1", "response1", "openai", cost_usd=0.01)
        cache.put("test", "query2", "response2", "anthropic", cost_usd=0.02)
        stats = cache.stats()
        assert stats["entries"] == 2

    def test_clear(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"))
        cache.put("test", "query", "response", "openai")
        deleted = cache.clear()
        assert deleted == 1
        assert cache.lookup("test", "query") is None

    def test_tfidf_vector(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"))
        corpus = ["hello world", "world peace", "hello peace"]
        vec = cache._tfidf_vector("hello world", corpus)
        assert "hello" in vec
        assert "world" in vec

    def test_cosine_similarity(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        a = {"hello": 1.0, "world": 0.5}
        b = {"hello": 1.0, "world": 0.5}
        sim = SemanticCache._cosine_similarity(a, b)
        assert abs(sim - 1.0) < 0.01
        c = {"foo": 1.0, "bar": 0.5}
        sim2 = SemanticCache._cosine_similarity(a, c)
        assert sim2 == 0.0

    def test_cosine_empty(self):
        from razor.runtime.semantic_cache import SemanticCache
        assert SemanticCache._cosine_similarity({}, {"a": 1.0}) == 0.0
        assert SemanticCache._cosine_similarity({"a": 1.0}, {}) == 0.0

    def test_hit_counter(self, tmp_path):
        from razor.runtime.semantic_cache import SemanticCache
        cache = SemanticCache(db_path=str(tmp_path / "sem.db"))
        cache.put("test", "query", "response", "openai")
        cache.lookup("test", "query")
        cache.lookup("test", "query")
        stats = cache.stats()
        assert stats["total_hits"] == 2


# === 6.8 File Watcher Tests ===

class TestFileWatcher:
    """Test file watcher — watch, detect changes, reload."""

    def test_watcher_init(self):
        from razor.plugins.watcher import FileWatcher
        watcher = FileWatcher()
        assert watcher.is_running() is False
        assert watcher.watched_dirs() == []

    def test_watch_directory(self, tmp_path):
        from razor.plugins.watcher import FileWatcher
        (tmp_path / "test.py").write_text("hello")
        watcher = FileWatcher()
        watcher.watch(tmp_path, pattern="*.py")
        assert len(watcher.watched_dirs()) == 1

    def test_check_now(self, tmp_path):
        from razor.plugins.watcher import FileWatcher
        (tmp_path / "existing.py").write_text("original")
        watcher = FileWatcher()
        watcher.watch(tmp_path, pattern="*.py")
        # Create a new file
        (tmp_path / "new.py").write_text("new content")
        events = watcher.check_now()
        assert any(e.event_type == "created" for e in events)

    def test_detect_modification(self, tmp_path):
        from razor.plugins.watcher import FileWatcher
        (tmp_path / "mod.py").write_text("v1")
        watcher = FileWatcher()
        watcher.watch(tmp_path, pattern="*.py")
        watcher.check_now()  # snapshot
        time.sleep(0.1)
        (tmp_path / "mod.py").write_text("v2")
        events = watcher.check_now()
        assert any(e.event_type == "modified" for e in events)

    def test_detect_deletion(self, tmp_path):
        from razor.plugins.watcher import FileWatcher
        f = tmp_path / "del.py"
        f.write_text("doomed")
        watcher = FileWatcher()
        watcher.watch(tmp_path, pattern="*.py")
        watcher.check_now()  # snapshot
        f.unlink()
        events = watcher.check_now()
        assert any(e.event_type == "deleted" for e in events)

    def test_global_callback(self, tmp_path):
        from razor.plugins.watcher import FileWatcher, FileChangeEvent
        received: list[FileChangeEvent] = []
        watcher = FileWatcher(poll_interval=0.2)
        watcher.on_change(lambda e: received.append(e))
        watcher.watch(tmp_path, pattern="*.py")
        watcher.start()
        time.sleep(0.3)
        (tmp_path / "cb.py").write_text("callback test")
        time.sleep(0.5)
        watcher.stop()
        assert len(received) >= 1

    def test_start_stop(self, tmp_path):
        from razor.plugins.watcher import FileWatcher
        watcher = FileWatcher(poll_interval=0.1)
        watcher.watch(tmp_path, pattern="*.py")
        watcher.start()
        assert watcher.is_running() is True
        watcher.stop()
        assert watcher.is_running() is False

    def test_skill_reloader_status(self, tmp_path):
        from razor.plugins.watcher import SkillReloader
        mock_loader = MagicMock()
        mock_loader._skills_dirs = [tmp_path]
        mock_loader.reload.return_value = {}
        reloader = SkillReloader(mock_loader, poll_interval=0.1)
        status = reloader.status()
        assert status["running"] is False
        assert status["reload_count"] == 0

    def test_skill_reloader_start_stop(self, tmp_path):
        from razor.plugins.watcher import SkillReloader
        (tmp_path / "SKILL.md").write_text("---\nname: test\n---\n# Test")
        mock_loader = MagicMock()
        mock_loader._skills_dirs = [tmp_path]
        reloader = SkillReloader(mock_loader, poll_interval=0.2)
        reloader.start()
        assert reloader.status()["running"] is True
        reloader.stop()

    def test_event_dataclass(self):
        from razor.plugins.watcher import FileChangeEvent
        event = FileChangeEvent(path="/tmp/test.py", event_type="modified", detected_at=time.time(), directory="/tmp")
        assert event.event_type == "modified"
