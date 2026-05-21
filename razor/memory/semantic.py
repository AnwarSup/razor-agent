"""Semantic memory: tenant-isolated stable facts backed by SQLite."""

from __future__ import annotations

import json
from typing import Any

from razor.db import SafeDB


class SemanticStore:
    """Persistent semantic store backed by SQLite with tenant isolation."""

    def __init__(self, db_path: str = "~/.config/razor/semantic.db"):
        self._db = SafeDB(db_path)
        self._init_db()

    def _init_db(self) -> None:
        with self._db.write() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    key TEXT NOT NULL,
                    value TEXT,
                    updated_at TEXT,
                    UNIQUE(tenant_id, key)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_tenant_key ON facts(tenant_id, key)")

    def set(self, key: str, value: Any, tenant_id: str = "system") -> None:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        with self._db.write() as conn:
            conn.execute(
                "INSERT INTO facts(tenant_id, key, value, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT(tenant_id, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (tenant_id, key, json.dumps(value), now),
            )

    def get(self, key: str, tenant_id: str = "system") -> Any | None:
        with self._db.read() as conn:
            row = conn.execute("SELECT value FROM facts WHERE tenant_id=? AND key=?", (tenant_id, key)).fetchone()
            if not row:
                return None
            try:
                return json.loads(row["value"])
            except Exception:
                return row["value"]

    def items(self, tenant_id: str = "system") -> list[tuple[str, Any]]:
        with self._db.read() as conn:
            rows = conn.execute("SELECT key, value FROM facts WHERE tenant_id=?", (tenant_id,)).fetchall()
        out: list[tuple[str, Any]] = []
        for r in rows:
            try:
                out.append((r["key"], json.loads(r["value"])))
            except Exception:
                out.append((r["key"], r["value"]))
        return out

    def query(self, query: str, tenant_id: str = "system") -> list[dict[str, Any]]:
        q = f"%{query}%"
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT key, value FROM facts WHERE tenant_id=? AND (key LIKE ? OR value LIKE ?)",
                (tenant_id, q, q),
            ).fetchall()
        results = []
        for r in rows:
            try:
                v = json.loads(r["value"])
            except Exception:
                v = r["value"]
            results.append({"key": r["key"], "value": v})
        return results
