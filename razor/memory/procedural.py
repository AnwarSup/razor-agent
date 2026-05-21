"""Procedural memory: tenant-isolated skill registry and executable workflows."""

from __future__ import annotations

import json
from typing import Any

from razor.db import SafeDB


class SkillRegistry:
    """Registry for procedural skills with lifecycle management."""

    JSON_FIELDS = {
        "parameter_schema", "required_tools", "required_secrets", "invalidation_rules", "steps", "tool_calls", "tags",
    }

    def __init__(self, db_path: str = "~/.config/razor/skills.db", tenant_id: str = "system"):
        self._db = SafeDB(db_path)
        self.tenant_id = tenant_id
        self._init_db()

    def for_tenant(self, tenant_id: str) -> "SkillRegistry":
        self.tenant_id = tenant_id or "system"
        return self

    def _init_db(self):
        with self._db.write() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS skills (
                    skill_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    is_global INTEGER DEFAULT 0,
                    title TEXT,
                    description TEXT,
                    parameter_schema TEXT,
                    required_tools TEXT,
                    required_secrets TEXT,
                    dependency_fingerprint TEXT,
                    stability_score REAL,
                    success_count INTEGER,
                    failure_count INTEGER,
                    status TEXT,
                    created_at TEXT,
                    last_validated TEXT,
                    invalidation_rules TEXT,
                    signature TEXT,
                    steps TEXT,
                    tool_calls TEXT,
                    total_saved_tokens INTEGER DEFAULT 0,
                    total_saved_cost_usd REAL DEFAULT 0,
                    usage_count INTEGER DEFAULT 0,
                    last_used TEXT,
                    tags TEXT,
                    author TEXT,
                    rating REAL,
                    PRIMARY KEY (tenant_id, skill_id)
                )
            """)
            cols = {row[1] for row in conn.execute("PRAGMA table_info(skills)").fetchall()}
            for name, ddl in {
                "tenant_id": "TEXT NOT NULL DEFAULT 'system'",
                "is_global": "INTEGER DEFAULT 0",
                "signature": "TEXT",
                "steps": "TEXT",
                "tool_calls": "TEXT",
                "total_saved_tokens": "INTEGER DEFAULT 0",
                "total_saved_cost_usd": "REAL DEFAULT 0",
                "heal_attempt_count": "INTEGER DEFAULT 0",
                "usage_count": "INTEGER DEFAULT 0",
                "last_used": "TEXT",
                "tags": "TEXT",
                "author": "TEXT",
                "rating": "REAL",
            }.items():
                if name not in cols:
                    conn.execute(f"ALTER TABLE skills ADD COLUMN {name} {ddl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_skills_tenant_status ON skills(tenant_id, status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_skills_global ON skills(is_global, status)")

    def register(self, skill_id: str, metadata: dict[str, Any]) -> None:
        tenant_id = metadata.get("tenant_id", self.tenant_id) or "system"
        is_global = 1 if metadata.get("is_global") or tenant_id == "system" else 0
        with self._db.write() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO skills
                   (skill_id, tenant_id, is_global, title, description, parameter_schema, required_tools,
                    required_secrets, dependency_fingerprint, stability_score,
                    success_count, failure_count, status, created_at, last_validated,
                    invalidation_rules, signature, steps, tool_calls,
                    total_saved_tokens, total_saved_cost_usd, usage_count, last_used, tags, author, rating)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    skill_id, tenant_id, is_global,
                    metadata.get("title"), metadata.get("description"),
                    json.dumps(metadata.get("parameter_schema", {})),
                    json.dumps(metadata.get("required_tools", [])),
                    json.dumps(metadata.get("required_secrets", [])),
                    metadata.get("dependency_fingerprint"), metadata.get("stability_score", 0.0),
                    metadata.get("success_count", 0), metadata.get("failure_count", 0),
                    metadata.get("status", "candidate"), metadata.get("created_at"), metadata.get("last_validated"),
                    json.dumps(metadata.get("invalidation_rules", {})), metadata.get("signature"),
                    json.dumps(metadata.get("steps", [])), json.dumps(metadata.get("tool_calls", [])),
                    metadata.get("total_saved_tokens", metadata.get("total_tokens_saved", 0)),
                    metadata.get("total_saved_cost_usd", metadata.get("total_cost_saved_usd", 0.0)),
                    metadata.get("usage_count", 0), metadata.get("last_used"),
                    json.dumps(metadata.get("tags", [])), metadata.get("author", "system"),
                    metadata.get("rating", 0.0),
                ),
            )

    def get(self, skill_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        tid = tenant_id or self.tenant_id
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM skills WHERE skill_id=? AND (tenant_id=? OR is_global=1) ORDER BY is_global ASC LIMIT 1",
                (skill_id, tid),
            ).fetchone()
            return self._decode(dict(row)) if row else None

    def find_candidates(self, user_input: str, include_candidates: bool = True, tenant_id: str | None = None) -> list[dict[str, Any]]:
        tid = tenant_id or self.tenant_id
        with self._db.read() as conn:
            words = [f"%{w}%" for w in user_input.split()[:3] if len(w) > 2]
            if not words:
                return []
            placeholders = " OR ".join(["title LIKE ? OR description LIKE ? OR signature LIKE ?"] * len(words))
            params: list[Any] = []
            for w in words:
                params.extend([w, w, w])
            statuses = "'active', 'degraded', 'candidate'" if include_candidates else "'active', 'degraded'"
            rows = conn.execute(
                f"""SELECT * FROM skills
                    WHERE ({placeholders}) AND status IN ({statuses})
                      AND (tenant_id=? OR is_global=1)
                    ORDER BY is_global ASC, stability_score DESC, success_count DESC LIMIT 5""",
                tuple(params + [tid]),
            ).fetchall()
            return [self._decode(dict(r)) for r in rows]

    def update_status(self, skill_id: str, status: str, tenant_id: str | None = None) -> None:
        tid = tenant_id or self.tenant_id
        with self._db.write() as conn:
            conn.execute("UPDATE skills SET status=? WHERE skill_id=? AND tenant_id=?", (status, skill_id, tid))

    def record_failure(self, skill_id: str, tenant_id: str | None = None, degrade_after: int = 3) -> dict[str, Any] | None:
        tid = tenant_id or self.tenant_id
        with self._db.write() as conn:
            conn.execute("UPDATE skills SET failure_count=COALESCE(failure_count,0)+1 WHERE skill_id=? AND tenant_id=?", (skill_id, tid))
            row = conn.execute("SELECT * FROM skills WHERE skill_id=? AND tenant_id=?", (skill_id, tid)).fetchone()
            if row and (row["failure_count"] or 0) >= degrade_after:
                conn.execute("UPDATE skills SET status='degraded' WHERE skill_id=? AND tenant_id=?", (skill_id, tid))
        return self._decode(dict(row)) if row else None

    def record_heal_attempt(self, skill_id: str, tenant_id: str | None = None) -> None:
        tid = tenant_id or self.tenant_id
        with self._db.write() as conn:
            conn.execute("UPDATE skills SET heal_attempt_count=COALESCE(heal_attempt_count,0)+1 WHERE skill_id=? AND tenant_id=?", (skill_id, tid))

    def record_success(self, skill_id: str, tenant_id: str | None = None) -> None:
        tid = tenant_id or self.tenant_id
        with self._db.write() as conn:
            conn.execute("UPDATE skills SET success_count=COALESCE(success_count,0)+1, status='active' WHERE skill_id=? AND tenant_id=?", (skill_id, tid))

    def list_all(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return all skills for current tenant (plus global), optionally filtered by status."""
        tid = self.tenant_id
        with self._db.read() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM skills WHERE (tenant_id=? OR is_global=1) AND status=? ORDER BY status, stability_score DESC",
                    (tid, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM skills WHERE tenant_id=? OR is_global=1 ORDER BY status, stability_score DESC",
                    (tid,),
                ).fetchall()
        return [self._decode(dict(r)) for r in rows]

    def _decode(self, row: dict[str, Any]) -> dict[str, Any]:
        for field in self.JSON_FIELDS:
            if field in row and isinstance(row[field], str):
                try:
                    row[field] = json.loads(row[field])
                except json.JSONDecodeError:
                    row[field] = [] if field in {"required_tools", "required_secrets", "steps", "tool_calls"} else {}
        return row
