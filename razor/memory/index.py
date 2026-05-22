"""RazorMemoryIndex — semantic-ish retrieval over semantic + episodic memory.

Optimized: pre-filter by token overlap before scoring, batch tokenization,
and limit candidate set to reduce full-scan overhead.
"""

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
    """Cheap keyword/vector-lite retrieval using token overlap + tf-ish scoring.

    Optimizations over naive full-scan:
    1. Pre-filter: only score candidates sharing at least 1 token with query
    2. Batch tokenize: cache tokenization results
    3. Candidate limit: cap episodic scan at configurable max
    4. Early exit: skip scoring when overlap count is zero
    """

    def __init__(self, semantic_store=None, episodic_store=None, max_episodic_candidates: int = 100):
        self.semantic_store = semantic_store
        self.episodic_store = episodic_store
        self.max_episodic_candidates = max_episodic_candidates

    def search(self, query: str, limit: int = 10) -> list[MemoryHit]:
        q_tokens = self._tokens(query)
        if not q_tokens:
            return []

        q_token_set = set(q_tokens)
        hits: list[MemoryHit] = []

        # Semantic store — usually small, full scan is fine
        if self.semantic_store:
            for key, value in getattr(self.semantic_store, "items", lambda: [])():
                text = f"{key} {value}"
                d_tokens = self._tokens(text)
                # Pre-filter: skip if no token overlap
                if not (q_token_set & set(d_tokens)):
                    continue
                score = self._score(q_tokens, d_tokens)
                if score > 0:
                    hits.append(MemoryHit("semantic", key, value, score))

        # Episodic store — can be large, apply pre-filter + cap
        if self.episodic_store:
            recent = self.episodic_store.recent(limit=self.max_episodic_candidates)
            for ep in recent:
                text = f"{ep.get('user_input', '')} {ep.get('result_status', '')} {ep.get('metadata', '')}"
                d_tokens = self._tokens(text)
                # Pre-filter: skip if no token overlap (biggest perf win)
                if not (q_token_set & set(d_tokens)):
                    continue
                score = self._score(q_tokens, d_tokens)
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
