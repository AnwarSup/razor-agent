"""RazorCache — semantic LLM response caching.

Caches LLM responses by task signature + input similarity.
Returns cached output when similarity score >= threshold,
saving full provider cost on repeated/similar queries.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class CacheHit:
    """Result of a cache lookup."""

    output: str
    score: float
    cached_at: float
    provider: str
    model: str | None
    saved_cost_usd: float
    saved_tokens: int


class RazorCache:
    """Semantic-ish cache for LLM responses.

    Two-tier match:
      1. Exact hash (signature + input) → instant hit
      2. Token-overlap similarity ≥ threshold → fuzzy hit

    Each tenant has isolated cache. TTL defaults to 7 days.
    """

    def __init__(
        self,
        db_path: str | Path = "~/.config/razor/cache.db",
        similarity_threshold: float = 0.85,
        ttl_seconds: int = 7 * 86400,
        max_entries: int = 10_000,
    ):
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.similarity_threshold = similarity_threshold
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._init_db()

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS razor_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    signature TEXT NOT NULL,
                    input_hash TEXT NOT NULL,
                    input_text TEXT NOT NULL,
                    input_tokens TEXT NOT NULL,
                    output TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT,
                    cost_usd REAL NOT NULL DEFAULT 0,
                    tokens_used INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    hits INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_sig "
                "ON razor_cache(tenant_id, signature)"
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_hash "
                "ON razor_cache(tenant_id, input_hash)"
            )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _tokens(text: str) -> set[str]:
        return set(re.findall(r"[a-zA-Z0-9_]+", str(text).lower()))

    @staticmethod
    def _trigrams(text: str) -> list[str]:
        """Generate character trigrams for fuzzy matching."""
        t = str(text).lower().strip()
        if len(t) < 3:
            return [t] if t else []
        return [t[i:i+3] for i in range(len(t) - 2)]

    @staticmethod
    def _hash(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _similarity(a: set[str], b: set[str]) -> float:
        """Cosine similarity over character trigrams (much better than Jaccard for fuzzy match)."""
        if not a or not b:
            return 0.0
        # Build trigram frequency vectors
        tri_a = RazorCache._trigrams(" ".join(sorted(a)))
        tri_b = RazorCache._trigrams(" ".join(sorted(b)))
        if not tri_a or not tri_b:
            return 0.0

        # Count frequencies
        freq_a: dict[str, int] = {}
        freq_b: dict[str, int] = {}
        for t in tri_a:
            freq_a[t] = freq_a.get(t, 0) + 1
        for t in tri_b:
            freq_b[t] = freq_b.get(t, 0) + 1

        # Cosine: dot(a,b) / (|a| * |b|)
        all_keys = set(freq_a.keys()) | set(freq_b.keys())
        dot = sum(freq_a.get(k, 0) * freq_b.get(k, 0) for k in all_keys)
        mag_a = sum(v * v for v in freq_a.values()) ** 0.5
        mag_b = sum(v * v for v in freq_b.values()) ** 0.5
        if mag_a == 0 or mag_b == 0:
            return 0.0
        return dot / (mag_a * mag_b)

    def lookup(
        self,
        signature: str,
        input_text: str,
        tenant_id: str = "system",
    ) -> CacheHit | None:
        """Look up cache by signature + input.

        Args:
            signature: task signature (e.g. provider+mode+model)
            input_text: user input text
            tenant_id: tenant scope

        Returns:
            CacheHit if a usable cache entry exists, else None.
        """
        input_hash = self._hash(input_text)
        now = time.time()
        ttl_floor = now - self.ttl_seconds

        with self._conn() as c:
            # Tier 1: exact hash match (cheapest)
            row = c.execute(
                """
                SELECT * FROM razor_cache
                WHERE tenant_id = ? AND signature = ? AND input_hash = ?
                  AND created_at >= ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (tenant_id, signature, input_hash, ttl_floor),
            ).fetchone()

            if row:
                c.execute(
                    "UPDATE razor_cache SET hits = hits + 1 WHERE id = ?",
                    (row["id"],),
                )
                return CacheHit(
                    output=row["output"],
                    score=1.0,
                    cached_at=row["created_at"],
                    provider=row["provider"],
                    model=row["model"],
                    saved_cost_usd=row["cost_usd"],
                    saved_tokens=row["tokens_used"],
                )

            # Tier 2: fuzzy match by token overlap (scan recent entries)
            q_tokens = self._tokens(input_text)
            if not q_tokens:
                return None

            candidates = c.execute(
                """
                SELECT * FROM razor_cache
                WHERE tenant_id = ? AND signature = ? AND created_at >= ?
                ORDER BY created_at DESC LIMIT 50
                """,
                (tenant_id, signature, ttl_floor),
            ).fetchall()

            best: tuple[float, sqlite3.Row] | None = None
            for cand in candidates:
                try:
                    cand_tokens = set(json.loads(cand["input_tokens"]))
                except (json.JSONDecodeError, TypeError):
                    continue
                score = self._similarity(q_tokens, cand_tokens)
                if score >= self.similarity_threshold and (
                    best is None or score > best[0]
                ):
                    best = (score, cand)

            if best:
                score, row = best
                c.execute(
                    "UPDATE razor_cache SET hits = hits + 1 WHERE id = ?",
                    (row["id"],),
                )
                return CacheHit(
                    output=row["output"],
                    score=score,
                    cached_at=row["created_at"],
                    provider=row["provider"],
                    model=row["model"],
                    saved_cost_usd=row["cost_usd"],
                    saved_tokens=row["tokens_used"],
                )

        return None

    def put(
        self,
        signature: str,
        input_text: str,
        output: str,
        provider: str,
        model: str | None = None,
        cost_usd: float = 0.0,
        tokens_used: int = 0,
        tenant_id: str = "system",
    ) -> None:
        """Store a fresh LLM response in cache."""
        input_hash = self._hash(input_text)
        tokens = json.dumps(sorted(self._tokens(input_text)))
        with self._conn() as c:
            c.execute(
                """
                INSERT INTO razor_cache
                (tenant_id, signature, input_hash, input_text, input_tokens,
                 output, provider, model, cost_usd, tokens_used, created_at, hits)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    tenant_id,
                    signature,
                    input_hash,
                    input_text,
                    tokens,
                    output,
                    provider,
                    model,
                    cost_usd,
                    tokens_used,
                    time.time(),
                ),
            )
            # Cap at max_entries (delete oldest)
            c.execute(
                """
                DELETE FROM razor_cache WHERE id IN (
                    SELECT id FROM razor_cache
                    WHERE tenant_id = ?
                    ORDER BY created_at DESC LIMIT -1 OFFSET ?
                )
                """,
                (tenant_id, self.max_entries),
            )

    def stats(self, tenant_id: str = "system") -> dict[str, Any]:
        """Aggregate cache stats for a tenant."""
        with self._conn() as c:
            row = c.execute(
                """
                SELECT
                    COUNT(*) AS entries,
                    COALESCE(SUM(hits), 0) AS total_hits,
                    COALESCE(SUM(hits * cost_usd), 0) AS saved_usd,
                    COALESCE(SUM(hits * tokens_used), 0) AS saved_tokens
                FROM razor_cache WHERE tenant_id = ?
                """,
                (tenant_id,),
            ).fetchone()
            return {
                "entries": row["entries"],
                "total_hits": row["total_hits"],
                "saved_usd": float(row["saved_usd"] or 0),
                "saved_tokens": int(row["saved_tokens"] or 0),
            }

    def clear(self, tenant_id: str | None = None) -> int:
        """Clear cache. Returns rows deleted."""
        with self._conn() as c:
            if tenant_id:
                cur = c.execute(
                    "DELETE FROM razor_cache WHERE tenant_id = ?", (tenant_id,)
                )
            else:
                cur = c.execute("DELETE FROM razor_cache")
            return cur.rowcount

    @staticmethod
    def make_signature(provider: str, model: str | None, mode: str) -> str:
        """Stable signature for routing context."""
        return f"{provider}::{model or 'default'}::{mode}"
