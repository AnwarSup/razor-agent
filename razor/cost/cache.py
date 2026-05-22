"""Semantic prompt cache for RazorCut Engine — with LRU eviction and TTL."""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from dataclasses import dataclass


@dataclass
class CacheHit:
    key: str
    summary: str
    tokens_saved: int


class SemanticPromptCache:
    """In-process LRU cache with TTL for repeated task/context summaries."""

    DEFAULT_MAX_ENTRIES = 1000
    DEFAULT_TTL_SECONDS = 3600  # 1 hour

    def __init__(
        self,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ):
        self._cache: OrderedDict[str, tuple[str, float]] = OrderedDict()
        self._max_entries = max_entries
        self._ttl_seconds = ttl_seconds

    def get(self, task: str, context: str) -> CacheHit | None:
        key = self.key(task, context)
        entry = self._cache.get(key)
        if not entry:
            return None
        summary, ts = entry
        if time.monotonic() - ts > self._ttl_seconds:
            # expired
            del self._cache[key]
            return None
        # move to end (most recently used)
        self._cache.move_to_end(key)
        return CacheHit(key=key, summary=summary, tokens_saved=max(0, len(context) // 4 - len(summary) // 4))

    def put(self, task: str, context: str, summary: str) -> str:
        key = self.key(task, context)
        if key in self._cache:
            self._cache.move_to_end(key)
        self._cache[key] = (summary, time.monotonic())
        # evict oldest if over limit
        while len(self._cache) > self._max_entries:
            self._cache.popitem(last=False)
        return key

    def key(self, task: str, context: str) -> str:
        norm = " ".join((task + "\n" + context).lower().split())
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]

    def clear(self) -> int:
        """Clear all cache entries. Returns count of evicted entries."""
        count = len(self._cache)
        self._cache.clear()
        return count

    @property
    def size(self) -> int:
        return len(self._cache)
