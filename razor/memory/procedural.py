"""Procedural memory: tenant-isolated skill registry and executable workflows.

Phase 2 enhancements:
- Skill versioning with rollback on degrade
- Auto-invalidation for stale/unused skills
- Last-used tracking for lifecycle management
"""

from __future__ import annotations

import json
import time
from typing import Any

from razor.db import SafeDB


class SkillRegistry:
    """Registry for procedural skills with lifecycle management.

    Phase 2 features:
    - Version tracking: each update increments version, snapshots previous state
    - Rollback: revert to previous version when a skill degrades
    - Auto-invalidation: disable skills unused for >stale_days or with high failure rates
    """

    JSON_FIELDS = {
        "parameter_schema", "required_tools", "required_secrets", "invalidation_rules", "steps", "tool_calls",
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
                # Phase 2: versioning + lifecycle
                "version": "INTEGER DEFAULT 1",
                "previous_version_data": "TEXT",
                "last_used_at": "REAL",
                "total_uses": "INTEGER DEFAULT 0",
            }.items():
                if name not in cols:
                    conn.execute(f"ALTER TABLE skills ADD COLUMN {name} {ddl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_skills_tenant_status ON skills(tenant_id, status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_skills_global ON skills(is_global, status)")

            # Version snapshots table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS skill_versions (
                    skill_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    version INTEGER NOT NULL,
                    snapshot TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (tenant_id, skill_id, version)
                )
            """)

    def register(self, skill_id: str, metadata: dict[str, Any]) -> None:
        tenant_id = metadata.get("tenant_id", self.tenant_id) or "system"
        is_global = 1 if metadata.get("is_global") or tenant_id == "system" else 0
        with self._db.write() as conn:
            # Snapshot current version before overwrite (versioning)
            existing = conn.execute(
                "SELECT version, title, description, steps, signature, stability_score FROM skills WHERE skill_id=? AND tenant_id=?",
                (skill_id, tenant_id),
            ).fetchone()
            new_version = 1
            if existing:
                old_ver = existing[0] or 1
                new_version = old_ver + 1
                snapshot = json.dumps({
                    "version": old_ver,
                    "title": existing[1], "description": existing[2],
                    "steps": existing[3], "signature": existing[4],
                    "stability_score": existing[5],
                })
                conn.execute(
                    "INSERT OR REPLACE INTO skill_versions (skill_id, tenant_id, version, snapshot, created_at) VALUES (?,?,?,?,?)",
                    (skill_id, tenant_id, old_ver, snapshot, time.time()),
                )

            conn.execute(
                """INSERT OR REPLACE INTO skills
                   (skill_id, tenant_id, is_global, title, description, parameter_schema, required_tools,
                    required_secrets, dependency_fingerprint, stability_score,
                    success_count, failure_count, status, created_at, last_validated,
                    invalidation_rules, signature, steps, tool_calls,
                    total_saved_tokens, total_saved_cost_usd, heal_attempt_count,
                    version, previous_version_data, last_used_at, total_uses)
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
                    metadata.get("total_saved_tokens", 0), metadata.get("total_saved_cost_usd", 0.0),
                    metadata.get("heal_attempt_count", 0),
                    new_version,
                    json.dumps({"version": new_version}),
                    metadata.get("last_used_at"),
                    metadata.get("total_uses", 0),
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
            statuses = "'active', 'degraded', 'stable', 'candidate'" if include_candidates else "'active', 'degraded', 'stable'"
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
            raw_row = conn.execute("SELECT * FROM skills WHERE skill_id=? AND tenant_id=?", (skill_id, tid)).fetchone()
            row = dict(raw_row) if raw_row else None
            if row and (row["failure_count"] or 0) >= degrade_after:
                conn.execute("UPDATE skills SET status=? WHERE skill_id=? AND tenant_id=?", ("degraded", skill_id, tid))
                row["status"] = "degraded"
        return self._decode(dict(row)) if row else None

    def record_heal_attempt(self, skill_id: str, tenant_id: str | None = None) -> None:
        tid = tenant_id or self.tenant_id
        with self._db.write() as conn:
            conn.execute("UPDATE skills SET heal_attempt_count=COALESCE(heal_attempt_count,0)+1 WHERE skill_id=? AND tenant_id=?", (skill_id, tid))

    def record_success(self, skill_id: str, tenant_id: str | None = None) -> None:
        tid = tenant_id or self.tenant_id
        now = time.time()
        with self._db.write() as conn:
            conn.execute(
                "UPDATE skills SET success_count=COALESCE(success_count,0)+1, status='active', "
                "last_used_at=?, total_uses=COALESCE(total_uses,0)+1 WHERE skill_id=? AND tenant_id=?",
                (now, skill_id, tid),
            )

    # ------------------------------------------------------------------
    # Phase 2: Versioning + Rollback
    # ------------------------------------------------------------------

    def rollback(self, skill_id: str, to_version: int | None = None, tenant_id: str | None = None) -> bool:
        """Rollback a skill to a previous version.

        Args:
            skill_id: The skill to rollback
            to_version: Specific version to rollback to. If None, rolls back to version N-1.
            tenant_id: Tenant scope

        Returns:
            True if rollback succeeded, False if no previous version found.
        """
        tid = tenant_id or self.tenant_id
        with self._db.write() as conn:
            if to_version is None:
                # Get current version and compute target
                current = conn.execute(
                    "SELECT version FROM skills WHERE skill_id=? AND tenant_id=?", (skill_id, tid)
                ).fetchone()
                if not current or (current[0] or 1) <= 1:
                    return False
                to_version = (current[0] or 1) - 1

            snapshot_row = conn.execute(
                "SELECT snapshot FROM skill_versions WHERE skill_id=? AND tenant_id=? AND version=?",
                (skill_id, tid, to_version),
            ).fetchone()
            if not snapshot_row:
                return False

            snapshot = json.loads(snapshot_row[0])
            conn.execute(
                "UPDATE skills SET title=?, steps=?, signature=?, stability_score=?, "
                "status='active', failure_count=0, version=? WHERE skill_id=? AND tenant_id=?",
                (snapshot.get("title"), snapshot.get("steps"), snapshot.get("signature"),
                 snapshot.get("stability_score", 0.0), to_version, skill_id, tid),
            )
            return True

    def get_versions(self, skill_id: str, tenant_id: str | None = None) -> list[dict[str, Any]]:
        """List all saved versions of a skill."""
        tid = tenant_id or self.tenant_id
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT version, snapshot, created_at FROM skill_versions WHERE skill_id=? AND tenant_id=? ORDER BY version DESC",
                (skill_id, tid),
            ).fetchall()
            result = []
            for r in rows:
                snap = json.loads(r[0] if isinstance(r[0], str) else r[1])
                snap["version"] = r[0] if isinstance(r[0], int) else snap.get("version")
                snap["saved_at"] = r[2]
                result.append(snap)
            return result

    # ------------------------------------------------------------------
    # Phase 2: Auto-invalidation for stale skills
    # ------------------------------------------------------------------

    def auto_invalidate(self, stale_days: int = 30, max_failure_rate: float = 0.8, tenant_id: str | None = None) -> list[str]:
        """Auto-invalidate skills that are stale or have high failure rates.

        Rules:
        1. If last_used_at is >stale_days ago AND status is not 'active' → set 'inactive'
        2. If failure_count / (success_count + failure_count) > max_failure_rate → set 'failed'
        3. If success_count == 0 AND failure_count >= 5 → set 'failed'

        Returns:
            List of skill_ids that were invalidated.
        """
        tid = tenant_id or self.tenant_id
        stale_threshold = time.time() - (stale_days * 86400)
        invalidated: list[str] = []

        with self._db.write() as conn:
            rows = conn.execute(
                "SELECT skill_id, status, success_count, failure_count, last_used_at, total_uses "
                "FROM skills WHERE tenant_id=? AND status NOT IN ('inactive', 'failed')",
                (tid,),
            ).fetchall()

            for r in rows:
                sid = r[0]
                status = r[1] or "candidate"
                successes = r[2] or 0
                failures = r[3] or 0
                last_used = r[4] or 0
                total = successes + failures

                should_invalidate = False
                new_status = status

                # Rule 1: stale and not actively used
                if last_used > 0 and last_used < stale_threshold and status != "active":
                    new_status = "inactive"
                    should_invalidate = True

                # Rule 2: high failure rate
                if total >= 5 and (failures / total) > max_failure_rate:
                    new_status = "failed"
                    should_invalidate = True

                # Rule 3: never succeeded and many failures
                if successes == 0 and failures >= 5:
                    new_status = "failed"
                    should_invalidate = True

                if should_invalidate and new_status != status:
                    conn.execute(
                        "UPDATE skills SET status=? WHERE skill_id=? AND tenant_id=?",
                        (new_status, sid, tid),
                    )
                    invalidated.append(sid)

        return invalidated

    def _decode(self, row: dict[str, Any]) -> dict[str, Any]:
        for field in self.JSON_FIELDS:
            if field in row and isinstance(row[field], str):
                try:
                    row[field] = json.loads(row[field])
                except json.JSONDecodeError:
                    row[field] = [] if field in {"required_tools", "required_secrets", "steps", "tool_calls"} else {}
        return row
