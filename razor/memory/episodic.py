"""Episodic memory: tenant-isolated execution trace store."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from razor.db import SafeDB


# Characters/tokens to strip from FTS5 query input to keep it valid
_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class EpisodicStore:
    """Stores execution traces with full tenant isolation."""

    def __init__(self, db_path: str = "~/.config/razor/memory.db"):
        self._db = SafeDB(db_path)
        self._fts_enabled = False
        self._init_schema()

    def _init_schema(self) -> None:
        with self._db.write() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS traces (
                    trace_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    task_id TEXT NOT NULL,
                    user_input TEXT,
                    plan_mode TEXT,
                    plan_model TEXT,
                    result_status TEXT,
                    token_input INTEGER,
                    token_output INTEGER,
                    cost_usd REAL,
                    latency_ms INTEGER,
                    created_at TEXT,
                    metadata TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tenant ON traces(tenant_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_task ON traces(task_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_input ON traces(user_input)")

            # Try to create FTS5 virtual table; tolerate environments without it.
            try:
                conn.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS traces_fts USING fts5(
                        trace_id UNINDEXED,
                        tenant_id UNINDEXED,
                        user_input,
                        plan_mode,
                        result_status,
                        tokenize = 'unicode61'
                    )
                """)
                self._fts_enabled = True
            except sqlite3.OperationalError:
                # FTS5 not compiled in — fall back to keyword search.
                self._fts_enabled = False

    # ─────────────────────────────────────────────────────────────────────
    # Write path
    # ─────────────────────────────────────────────────────────────────────

    def save(self, trace: dict[str, Any]) -> None:
        tenant_id = trace.get("metadata", {}).get("tenant_id", "") or "system"
        trace_id = trace["trace_id"]
        user_input = trace.get("user_input") or ""
        plan_mode = trace.get("plan_mode") or ""
        result_status = trace.get("result_status") or ""

        with self._db.write() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO traces
                   (trace_id, tenant_id, task_id, user_input, plan_mode, plan_model, result_status,
                    token_input, token_output, cost_usd, latency_ms, created_at, metadata)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    trace_id,
                    tenant_id,
                    trace["task_id"],
                    user_input,
                    trace.get("plan_mode"),
                    trace.get("plan_model"),
                    trace.get("result_status"),
                    trace.get("token_input", 0),
                    trace.get("token_output", 0),
                    trace.get("cost_usd", 0.0),
                    trace.get("latency_ms", 0),
                    trace.get("created_at", datetime.now(timezone.utc).isoformat()),
                    json.dumps(trace.get("metadata", {})),
                ),
            )

            if self._fts_enabled:
                try:
                    # INSERT OR REPLACE doesn't work directly on FTS5 virtual tables,
                    # so we delete + insert.
                    conn.execute("DELETE FROM traces_fts WHERE trace_id = ?", (trace_id,))
                    conn.execute(
                        """INSERT INTO traces_fts
                           (trace_id, tenant_id, user_input, plan_mode, result_status)
                           VALUES (?, ?, ?, ?, ?)""",
                        (trace_id, tenant_id, user_input, plan_mode, result_status),
                    )
                except sqlite3.OperationalError:
                    # FTS5 became unavailable mid-flight — disable and continue.
                    self._fts_enabled = False

    def delete(self, trace_id: str, tenant_id: str = "system") -> None:
        """Delete a trace and its FTS5 row."""
        with self._db.write() as conn:
            conn.execute(
                "DELETE FROM traces WHERE trace_id = ? AND tenant_id = ?",
                (trace_id, tenant_id),
            )
            if self._fts_enabled:
                try:
                    conn.execute(
                        "DELETE FROM traces_fts WHERE trace_id = ? AND tenant_id = ?",
                        (trace_id, tenant_id),
                    )
                except sqlite3.OperationalError:
                    pass

    # ─────────────────────────────────────────────────────────────────────
    # Read path
    # ─────────────────────────────────────────────────────────────────────

    def find_similar(self, user_input: str, limit: int = 5, tenant_id: str = "system") -> list[dict]:
        """Find traces similar to the given input, scoped by tenant.

        Uses FTS5 MATCH when available, otherwise falls back to keyword overlap
        over a recent slice of rows.
        """
        if not user_input or not user_input.strip():
            return []

        # Try FTS5 first
        if self._fts_enabled:
            try:
                return self._find_similar_fts(user_input, limit, tenant_id)
            except sqlite3.OperationalError:
                # Permanent fallback if FTS5 misbehaves.
                self._fts_enabled = False

        return self._find_similar_fallback(user_input, limit, tenant_id)

    def _find_similar_fts(self, user_input: str, limit: int, tenant_id: str) -> list[dict]:
        """FTS5-backed search."""
        # Build a safe OR-query from extracted tokens. Tokens shorter than 2
        # chars are dropped to avoid noise.
        tokens = [t for t in _FTS_TOKEN_RE.findall(user_input.lower()) if len(t) >= 2]
        if not tokens:
            return []

        # Deduplicate but keep order
        seen: set[str] = set()
        ordered = []
        for t in tokens:
            if t not in seen:
                seen.add(t)
                ordered.append(t)
        # FTS5 OR query
        query = " OR ".join(ordered[:32])  # cap query size

        sql = """
            SELECT t.*
            FROM traces_fts f
            JOIN traces t ON t.trace_id = f.trace_id
            WHERE f.user_input MATCH ?
              AND f.tenant_id = ?
              AND t.tenant_id = ?
            ORDER BY bm25(traces_fts) ASC
            LIMIT ?
        """
        rows = self._db.fetchall(sql, (query, tenant_id, tenant_id, limit))
        return [dict(r) for r in rows]

    def _find_similar_fallback(self, user_input: str, limit: int, tenant_id: str) -> list[dict]:
        """Original naive keyword overlap implementation (kept as fallback)."""
        keywords = [w.lower() for w in user_input.split() if len(w) > 3]
        if not keywords:
            return []
        rows = self._db.fetchall(
            "SELECT * FROM traces WHERE tenant_id=? ORDER BY created_at DESC LIMIT 200",
            (tenant_id,),
        )
        scored = []
        for row in rows:
            text = (row["user_input"] or "").lower()
            score = sum(1 for kw in keywords if kw in text)
            if score > 0:
                scored.append((score, dict(row)))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [r for _, r in scored[:limit]]

    def recent(self, limit: int = 50, tenant_id: str = "system") -> list[dict]:
        rows = self._db.fetchall(
            "SELECT * FROM traces WHERE tenant_id=? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, limit),
        )
        return [dict(r) for r in rows]

    def get_trace(self, trace_id: str, tenant_id: str = "system") -> dict | None:
        rows = self._db.fetchall(
            "SELECT * FROM traces WHERE trace_id=? AND tenant_id=?",
            (trace_id, tenant_id),
        )
        return dict(rows[0]) if rows else None

    def list_recent(self, limit: int = 20, tenant_id: str = "system") -> list[dict]:
        return self.recent(limit=limit, tenant_id=tenant_id)
