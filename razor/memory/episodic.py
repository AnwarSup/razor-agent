"""Episodic memory: tenant-isolated execution trace store."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from razor.db import SafeDB


class EpisodicStore:
    """Stores execution traces with full tenant isolation."""

    def __init__(self, db_path: str = "~/.config/razor/memory.db"):
        self._db = SafeDB(db_path)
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

    def save(self, trace: dict[str, Any]) -> None:
        tenant_id = trace.get("metadata", {}).get("tenant_id", "")
        with self._db.write() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO traces
                   (trace_id, tenant_id, task_id, user_input, plan_mode, plan_model, result_status,
                    token_input, token_output, cost_usd, latency_ms, created_at, metadata)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    trace["trace_id"],
                    tenant_id or "system",
                    trace["task_id"],
                    trace.get("user_input"),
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

    def find_similar(self, user_input: str, limit: int = 5, tenant_id: str = "system") -> list[dict]:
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
