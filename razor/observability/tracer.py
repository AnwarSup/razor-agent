"""Distributed tracing for Razor Agent executions — tenant-aware."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from razor.db import SafeDB


class Tracer:
    """SQLite-backed trace store with structured events and tenant isolation."""

    def __init__(self, db_path: str = "~/.config/razor/traces.db"):
        self._db = SafeDB(db_path)
        self._init_db()

    def _init_db(self):
        with self._db.write() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    trace_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    step_id TEXT,
                    component TEXT,
                    event TEXT,
                    mode TEXT,
                    selected_model TEXT,
                    selected_assets TEXT,
                    latency_ms INTEGER,
                    token_in INTEGER,
                    token_out INTEGER,
                    status TEXT,
                    metadata TEXT,
                    timestamp TEXT
                )
            """)
            cols = {c[1] for c in conn.execute("PRAGMA table_info(events)").fetchall()}
            if "tenant_id" not in cols:
                conn.execute("ALTER TABLE events ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'system'")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_trace ON events(trace_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tenant_event ON events(tenant_id, trace_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_task ON events(task_id)")

    def emit(self, event: dict[str, Any]) -> str:
        event_id = str(uuid4())
        tenant_id = event.get("metadata", {}).get("tenant_id", "system")
        with self._db.write() as conn:
            conn.execute(
                """INSERT INTO events
                   (event_id, tenant_id, trace_id, task_id, step_id, component, event, mode,
                    selected_model, selected_assets, latency_ms, token_in, token_out,
                    status, metadata, timestamp)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event_id, tenant_id,
                    event.get("trace_id"), event.get("task_id"), event.get("step_id"),
                    event.get("component"), event.get("event"), event.get("mode"),
                    event.get("selected_model"), json.dumps(event.get("selected_assets", [])),
                    event.get("latency_ms", 0), event.get("token_in", 0), event.get("token_out", 0),
                    event.get("status"), json.dumps(event.get("metadata", {})),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
        return event_id

    def get_trace(self, trace_id: str, tenant_id: str = "system") -> list[dict]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE trace_id=? AND tenant_id=? ORDER BY timestamp",
                (trace_id, tenant_id),
            ).fetchall()
            return [dict(r) for r in rows]

    def stats(self, tenant_id: str = "system") -> dict[str, Any]:
        with self._db.read() as conn:
            total = conn.execute("SELECT COUNT(*) FROM events WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
            by_mode = dict(conn.execute("SELECT mode, COUNT(*) FROM events WHERE tenant_id=? GROUP BY mode", (tenant_id,)).fetchall())
            by_status = dict(conn.execute("SELECT status, COUNT(*) FROM events WHERE tenant_id=? GROUP BY status", (tenant_id,)).fetchall())
            return {"total_events": total, "by_mode": by_mode, "by_status": by_status}
