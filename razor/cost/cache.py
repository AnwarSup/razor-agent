"""Semantic prompt cache for RazorCut Engine."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass
class CacheHit:
    key: str
    summary: str
    tokens_saved: int


class SemanticPromptCache:
    """Small in-process cache for repeated task/context summaries."""

    def __init__(self):
        self._cache: dict[str, str] = {}

    def get(self, task: str, context: str) -> CacheHit | None:
        key = self.key(task, context)
        summary = self._cache.get(key)
        if not summary:
            return None
        return CacheHit(key=key, summary=summary, tokens_saved=max(0, len(context) // 4 - len(summary) // 4))

    def put(self, task: str, context: str, summary: str) -> str:
        key = self.key(task, context)
        self._cache[key] = summary
        return key

    def key(self, task: str, context: str) -> str:
        norm = " ".join((task + "\n" + context).lower().split())
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]
