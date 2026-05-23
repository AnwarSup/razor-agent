"""Semantic Cache — embedding-based cache hits for Razor Agent.

Goes beyond trigram similarity — uses TF-IDF weighted vectors
for semantic matching of cached LLM responses.

Zero external deps — pure Python math (no numpy, no sklearn).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any

from razor.db import SafeDB


@dataclass
class SemanticHit:
    """A semantic cache hit."""
    output: str
    similarity: float
    cached_at: float
    provider: str
    model: str | None
    saved_cost_usd: float
    saved_tokens: int
    match_method: str  # "exact", "semantic", "fuzzy"


class SemanticCache:
    """Semantic cache using TF-IDF cosine similarity.

    Three-tier match:
    1. Exact hash → instant hit (score=1.0)
    2. TF-IDF cosine ≥ threshold → semantic hit
    3. Trigram cosine ≥ lower threshold → fuzzy hit

    Each tenant has isolated cache. TTL defaults to 7 days.
    """

    def __init__(self, db_path: str = "~/.config/razor/semantic_cache.db",
                 semantic_threshold: float = 0.75,
                 fuzzy_threshold: float = 0.55,
                 ttl_seconds: int = 7 * 86400):
        from pathlib import Path
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.semantic_threshold = semantic_threshold
        self.fuzzy_threshold = fuzzy_threshold
        self.ttl_seconds = ttl_seconds
        self.db = SafeDB(self.db_path)
        self._idf_cache: dict[str, float] = {}
        self._doc_count = 0
        self._init_db()

    def _init_db(self) -> None:
        with self.db.write() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS semantic_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    signature TEXT NOT NULL,
                    input_hash TEXT NOT NULL,
                    input_text TEXT NOT NULL,
                    input_tokens TEXT NOT NULL,
                    output TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT,
                    cost_usd REAL DEFAULT 0,
                    tokens_used INTEGER DEFAULT 0,
                    created_at REAL NOT NULL,
                    hits INTEGER DEFAULT 0,
                    embedding TEXT
                )
            """)
            c.execute("CREATE INDEX IF NOT EXISTS idx_sc_sig ON semantic_cache(tenant_id, signature)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_sc_hash ON semantic_cache(tenant_id, input_hash)")

    def lookup(self, signature: str, input_text: str, tenant_id: str = "system") -> SemanticHit | None:
        """Three-tier cache lookup: exact → semantic → fuzzy."""
        input_hash = hashlib.sha256(input_text.encode()).hexdigest()
        now = time.time()
        ttl_floor = now - self.ttl_seconds

        with self.db.write() as c:
            # Tier 1: Exact match
            row = c.execute(
                """SELECT * FROM semantic_cache
                   WHERE tenant_id = ? AND signature = ? AND input_hash = ? AND created_at >= ?
                   ORDER BY created_at DESC LIMIT 1""",
                (tenant_id, signature, input_hash, ttl_floor),
            ).fetchone()
            if row:
                c.execute("UPDATE semantic_cache SET hits = hits + 1 WHERE id = ?", (row["id"],))
                return SemanticHit(
                    output=row["output"], similarity=1.0, cached_at=row["created_at"],
                    provider=row["provider"], model=row["model"],
                    saved_cost_usd=row["cost_usd"], saved_tokens=row["tokens_used"],
                    match_method="exact",
                )

            # Tier 2 & 3: Semantic/fuzzy search
            candidates = c.execute(
                """SELECT * FROM semantic_cache
                   WHERE tenant_id = ? AND signature = ? AND created_at >= ?
                   ORDER BY created_at DESC LIMIT 100""",
                (tenant_id, signature, ttl_floor),
            ).fetchall()

        if not candidates:
            return None

        # Build TF-IDF vectors
        query_vec = self._tfidf_vector(input_text, [input_text] + [cand["input_text"] for cand in candidates])
        best_hit: SemanticHit | None = None

        for cand in candidates:
            cand_vec = self._tfidf_vector(cand["input_text"], [input_text] + [ci["input_text"] for ci in candidates])
            similarity = self._cosine_similarity(query_vec, cand_vec)

            match_method = None
            if similarity >= self.semantic_threshold:
                match_method = "semantic"
            elif similarity >= self.fuzzy_threshold:
                match_method = "fuzzy"

            if match_method and (best_hit is None or similarity > best_hit.similarity):
                best_hit = SemanticHit(
                    output=cand["output"], similarity=round(similarity, 4),
                    cached_at=cand["created_at"], provider=cand["provider"],
                    model=cand["model"], saved_cost_usd=cand["cost_usd"],
                    saved_tokens=cand["tokens_used"], match_method=match_method,
                )

        if best_hit:
            # Update hit counter
            with self.db.write() as c:
                for cand in candidates:
                    if cand["output"] == best_hit.output and cand["created_at"] == best_hit.cached_at:
                        c.execute("UPDATE semantic_cache SET hits = hits + 1 WHERE id = ?", (cand["id"],))
                        break

        return best_hit

    def put(self, signature: str, input_text: str, output: str, provider: str,
            model: str | None = None, cost_usd: float = 0.0, tokens_used: int = 0,
            tenant_id: str = "system") -> None:
        """Store a result in the semantic cache."""
        input_hash = hashlib.sha256(input_text.encode()).hexdigest()
        tokens_json = json.dumps(sorted(set(re.findall(r'[a-zA-Z0-9_]+', input_text.lower()))))

        with self.db.write() as c:
            c.execute(
                """INSERT OR REPLACE INTO semantic_cache
                   (tenant_id, signature, input_hash, input_text, input_tokens,
                    output, provider, model, cost_usd, tokens_used, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (tenant_id, signature, input_hash, input_text, tokens_json,
                 output, provider, model, cost_usd, tokens_used, time.time()),
            )

    def stats(self, tenant_id: str = "system") -> dict[str, Any]:
        """Get cache statistics."""
        with self.db.read() as c:
            row = c.execute(
                "SELECT COUNT(*) as entries, SUM(hits) as total_hits, SUM(cost_usd * hits) as saved FROM semantic_cache WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
        return {
            "entries": row["entries"] or 0,
            "total_hits": row["total_hits"] or 0,
            "estimated_saved_usd": round(row["saved"] or 0, 4),
        }

    def clear(self, tenant_id: str = "system") -> int:
        """Clear all cached entries for a tenant."""
        with self.db.write() as c:
            cur = c.execute("DELETE FROM semantic_cache WHERE tenant_id = ?", (tenant_id,))
            return cur.rowcount

    def _tokenize(self, text: str) -> list[str]:
        """Tokenize text into lowercase words."""
        return re.findall(r'[a-zA-Z0-9_]+', text.lower())

    def _tfidf_vector(self, text: str, corpus: list[str]) -> dict[str, float]:
        """Compute TF-IDF vector for text against a corpus."""
        tokens = self._tokenize(text)
        tf: dict[str, float] = {}
        for t in tokens:
            tf[t] = tf.get(t, 0) + 1
        # Normalize TF
        max_tf = max(tf.values()) if tf else 1
        for t in tf:
            tf[t] = 0.5 + 0.5 * (tf[t] / max_tf)

        # IDF from corpus
        n_docs = len(corpus)
        idf: dict[str, float] = {}
        all_tokens_set: set[str] = set()
        for doc in corpus:
            doc_tokens = set(self._tokenize(doc))
            all_tokens_set.update(doc_tokens)
            for t in doc_tokens:
                idf[t] = idf.get(t, 0) + 1
        for t in idf:
            idf[t] = math.log((n_docs + 1) / (idf[t] + 1)) + 1

        # TF-IDF
        vector: dict[str, float] = {}
        for t in tf:
            vector[t] = tf[t] * idf.get(t, 1.0)
        return vector

    @staticmethod
    def _cosine_similarity(a: dict[str, float], b: dict[str, float]) -> float:
        """Compute cosine similarity between two sparse vectors."""
        if not a or not b:
            return 0.0
        common_keys = set(a.keys()) & set(b.keys())
        dot = sum(a[k] * b[k] for k in common_keys)
        mag_a = math.sqrt(sum(v * v for v in a.values()))
        mag_b = math.sqrt(sum(v * v for v in b.values()))
        if mag_a == 0 or mag_b == 0:
            return 0.0
        return dot / (mag_a * mag_b)
