"""Tests for razor.cost.cache — SemanticPromptCache with LRU + TTL."""

from __future__ import annotations

import time
import pytest
from unittest.mock import patch
from razor.cost.cache import SemanticPromptCache, CacheHit


class TestSemanticPromptCache:
    """Cache hit/miss, TTL expiry, LRU eviction, and key determinism."""

    def setup_method(self):
        self.cache = SemanticPromptCache(max_entries=5, ttl_seconds=2)

    def test_put_and_get_hit(self):
        self.cache.put("summarize", "long context here", "short summary")
        hit = self.cache.get("summarize", "long context here")
        assert hit is not None
        assert hit.summary == "short summary"
        assert hit.tokens_saved >= 0

    def test_get_miss(self):
        hit = self.cache.get("nonexistent", "no context")
        assert hit is None

    def test_cache_hit_dataclass(self):
        hit = CacheHit(key="abc", summary="sum", tokens_saved=10)
        assert hit.key == "abc"
        assert hit.summary == "sum"
        assert hit.tokens_saved == 10

    def test_key_deterministic(self):
        k1 = self.cache.key("task A", "context B")
        k2 = self.cache.key("task A", "context B")
        assert k1 == k2

    def test_key_normalized(self):
        k1 = self.cache.key("Task A", "Context B")
        k2 = self.cache.key("task  a", "context  b")
        assert k1 == k2  # case + whitespace normalized

    def test_put_returns_key(self):
        key = self.cache.put("task", "ctx", "sum")
        assert isinstance(key, str)
        assert len(key) == 24  # sha256[:24]

    def test_lru_eviction(self):
        for i in range(6):
            self.cache.put(f"task_{i}", f"context_{i}", f"summary_{i}")
        assert self.cache.size == 5  # max_entries = 5
        # task_0 should be evicted
        assert self.cache.get("task_0", "context_0") is None
        # task_5 should still be there
        assert self.cache.get("task_5", "context_5") is not None

    def test_ttl_expiry(self):
        self.cache.put("expire_me", "ctx", "sum")
        assert self.cache.get("expire_me", "ctx") is not None
        # Fast-forward past TTL
        with patch("razor.cost.cache.time") as mock_time:
            mock_time.monotonic.return_value = time.monotonic() + 3  # ttl=2
            mock_time.side_effect = None
            hit = self.cache.get("expire_me", "ctx")
        assert hit is None

    def test_lru_move_to_end_on_get(self):
        # Fill cache to max
        for i in range(5):
            self.cache.put(f"t{i}", f"c{i}", f"s{i}")
        # Access t0 (moves to end)
        self.cache.get("t0", "c0")
        # Add new entry — should evict t1 (oldest), not t0
        self.cache.put("new", "new_ctx", "new_sum")
        assert self.cache.get("t0", "c0") is not None
        assert self.cache.get("t1", "c1") is None

    def test_put_updates_existing(self):
        self.cache.put("task", "ctx", "old_summary")
        self.cache.put("task", "ctx", "new_summary")
        hit = self.cache.get("task", "ctx")
        assert hit.summary == "new_summary"
        assert self.cache.size == 1

    def test_clear(self):
        for i in range(3):
            self.cache.put(f"t{i}", f"c{i}", f"s{i}")
        evicted = self.cache.clear()
        assert evicted == 3
        assert self.cache.size == 0

    def test_clear_empty(self):
        evicted = self.cache.clear()
        assert evicted == 0

    def test_size_property(self):
        assert self.cache.size == 0
        self.cache.put("a", "b", "c")
        assert self.cache.size == 1

    def test_default_constructor(self):
        big_cache = SemanticPromptCache()
        assert big_cache._max_entries == 1000
        assert big_cache._ttl_seconds == 3600
