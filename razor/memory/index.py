"""RazorMemoryIndex — semantic-ish retrieval over semantic + episodic memory."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any


@dataclass
class MemoryHit:
    source: str
    key: str
    value: Any
    score: float


class RazorMemoryIndex:
    """Cheap keyword/vector-lite retrieval using token overlap + tf-ish scoring."""

    def __init__(self, semantic_store=None, episodic_store=None):
        self.semantic_store = semantic_store
        self.episodic_store = episodic_store

    def search(self, query: str, limit: int = 10) -> list[MemoryHit]:
        q_tokens = self._tokens(query)
        hits: list[MemoryHit] = []

        if self.semantic_store:
            for key, value in getattr(self.semantic_store, "items", lambda: [])():
                text = f"{key} {value}"
                score = self._score(q_tokens, self._tokens(text))
                if score > 0:
                    hits.append(MemoryHit("semantic", key, value, score))

        if self.episodic_store:
            for ep in self.episodic_store.recent(limit=200):
                text = f"{ep.get('user_input', '')} {ep.get('result_status', '')} {ep.get('metadata', '')}"
                score = self._score(q_tokens, self._tokens(text))
                if score > 0:
                    hits.append(MemoryHit("episodic", ep.get("trace_id", ""), ep, score))

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    def _tokens(self, text: str) -> Counter:
        words = re.findall(r"[a-zA-Z0-9_]+", str(text).lower())
        return Counter(words)

    def _score(self, q: Counter, d: Counter) -> float:
        if not q or not d:
            return 0.0
        common = set(q) & set(d)
        if not common:
            return 0.0
        num = sum(q[t] * d[t] for t in common)
        denom = math.sqrt(sum(v * v for v in q.values())) * math.sqrt(sum(v * v for v in d.values()))
        return num / denom if denom else 0.0
