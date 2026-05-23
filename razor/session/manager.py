"""Session manager — persistent conversation sessions with turn history."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from razor.db import SafeDB


@dataclass
class Turn:
    """A single message in a conversation session."""

    turn_id: str
    session_id: str
    role: str  # user | assistant | tool
    content: str
    timestamp: float
    metadata: dict[str, Any] = field(default_factory=dict)
    tokens_used: int = 0
    cost_usd: float = 0.0


@dataclass
class Session:
    """A conversation session with metadata."""

    session_id: str
    tenant_id: str
    title: str
    created_at: float
    last_activity: float
    message_count: int
    status: str  # active | archived
    metadata: dict[str, Any] = field(default_factory=dict)


class SessionManager:
    """Persistent conversation sessions with turn history and FTS5 search.

    Thread-safe via SafeDB. All queries enforce tenant isolation.
    Gracefully degrades to LIKE search if SQLite lacks FTS5 support.
    """

    def __init__(
        self, db_path: Path | str = "sessions.db", tenant_id: str = "global"
    ) -> None:
        """Initialise session manager and create schema.

        Args:
            db_path: Path to SQLite database file.
            tenant_id: Default tenant for all operations.
        """
        self._db = SafeDB(db_path)
        self.tenant_id = tenant_id
        self._has_fts5 = self._check_fts5()
        self._init_schema()

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _check_fts5(self) -> bool:
        """Return True if this SQLite build supports FTS5."""
        try:
            with self._db.write() as conn:
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS _fts5_probe "
                    "USING fts5(x)"
                )
                conn.execute("DROP TABLE _fts5_probe")
            return True
        except (sqlite3.OperationalError, Exception):
            return False

    def _init_schema(self) -> None:
        """Create tables, indexes, and FTS5 virtual table with sync triggers."""
        with self._db.write() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    tenant_id  TEXT NOT NULL DEFAULT 'global',
                    title      TEXT,
                    created_at REAL,
                    last_activity REAL,
                    message_count INTEGER DEFAULT 0,
                    status     TEXT DEFAULT 'active',
                    metadata   TEXT DEFAULT '{}'
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_tenant "
                "ON sessions(tenant_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_status "
                "ON sessions(tenant_id, status)"
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS turns (
                    turn_id    TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    role       TEXT NOT NULL,
                    content    TEXT NOT NULL,
                    timestamp  REAL,
                    metadata   TEXT DEFAULT '{}',
                    tokens_used INTEGER DEFAULT 0,
                    cost_usd   REAL DEFAULT 0.0
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_turns_session "
                "ON turns(session_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_turns_timestamp "
                "ON turns(session_id, timestamp)"
            )

            if self._has_fts5:
                self._init_fts5(conn)

    def _init_fts5(self, conn: sqlite3.Connection) -> None:
        """Create FTS5 virtual table and sync triggers."""
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts
            USING fts5(content, session_id UNINDEXED, role UNINDEXED,
                       content='turns', content_rowid='rowid')
            """
        )
        # Triggers to keep FTS5 in sync with the turns table
        for stmt in [
            """
            CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN
                INSERT INTO turns_fts(rowid, content, session_id, role)
                VALUES (new.rowid, new.content, new.session_id, new.role);
            END
            """,
            """
            CREATE TRIGGER IF NOT EXISTS turns_ad AFTER DELETE ON turns BEGIN
                INSERT INTO turns_fts(turns_fts, rowid, content, session_id, role)
                VALUES ('delete', old.rowid, old.content, old.session_id, old.role);
            END
            """,
            """
            CREATE TRIGGER IF NOT EXISTS turns_au AFTER UPDATE ON turns BEGIN
                INSERT INTO turns_fts(turns_fts, rowid, content, session_id, role)
                VALUES ('delete', old.rowid, old.content, old.session_id, old.role);
                INSERT INTO turns_fts(rowid, content, session_id, role)
                VALUES (new.rowid, new.content, new.session_id, new.role);
            END
            """,
        ]:
            conn.execute(stmt)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _row_to_session(self, row: sqlite3.Row) -> Session:
        """Convert a DB row to a Session dataclass."""
        return Session(
            session_id=row["session_id"],
            tenant_id=row["tenant_id"],
            title=row["title"] or "",
            created_at=row["created_at"],
            last_activity=row["last_activity"],
            message_count=row["message_count"],
            status=row["status"],
            metadata=json.loads(row["metadata"] or "{}"),
        )

    def _row_to_turn(self, row: sqlite3.Row) -> Turn:
        """Convert a DB row to a Turn dataclass."""
        return Turn(
            turn_id=row["turn_id"],
            session_id=row["session_id"],
            role=row["role"],
            content=row["content"],
            timestamp=row["timestamp"],
            metadata=json.loads(row["metadata"] or "{}"),
            tokens_used=row["tokens_used"],
            cost_usd=row["cost_usd"],
        )

    @property
    def fts5_available(self) -> bool:
        """Whether FTS5 is available for this database."""
        return self._has_fts5

    # ------------------------------------------------------------------
    # Tenant management
    # ------------------------------------------------------------------

    def for_tenant(self, tenant_id: str) -> SessionManager:
        """Return a new manager scoped to *tenant_id* (fluent).

        Reuses the same database connection; only the tenant filter changes.
        """
        clone = SessionManager.__new__(SessionManager)
        clone._db = self._db
        clone.tenant_id = tenant_id
        clone._has_fts5 = self._has_fts5
        return clone

    # ------------------------------------------------------------------
    # Session CRUD
    # ------------------------------------------------------------------

    def create_session(
        self, title: str | None = None, metadata: dict | None = None
    ) -> Session:
        """Create a new conversation session.

        Args:
            title: Optional human-readable title.
            metadata: Arbitrary metadata dict.

        Returns:
            The newly created Session.
        """
        now = datetime.now(timezone.utc).timestamp()
        session_id = str(uuid4())
        with self._db.write() as conn:
            conn.execute(
                """
                INSERT INTO sessions
                    (session_id, tenant_id, title, created_at, last_activity,
                     message_count, status, metadata)
                VALUES (?, ?, ?, ?, ?, 0, 'active', ?)
                """,
                (
                    session_id,
                    self.tenant_id,
                    title or f"Session {session_id[:8]}",
                    now,
                    now,
                    json.dumps(metadata or {}),
                ),
            )
        return Session(
            session_id=session_id,
            tenant_id=self.tenant_id,
            title=title or f"Session {session_id[:8]}",
            created_at=now,
            last_activity=now,
            message_count=0,
            status="active",
            metadata=metadata or {},
        )

    def get_session(self, session_id: str) -> Session | None:
        """Retrieve a session by ID, scoped to current tenant.

        Args:
            session_id: The session identifier.

        Returns:
            Session or None if not found.
        """
        rows = self._db.fetchall(
            "SELECT * FROM sessions WHERE session_id=? AND tenant_id=?",
            (session_id, self.tenant_id),
        )
        return self._row_to_session(rows[0]) if rows else None

    def list_sessions(
        self, limit: int = 20, status: str = "active"
    ) -> list[Session]:
        """List sessions ordered by most recent activity.

        Args:
            limit: Maximum sessions to return.
            status: Filter by status (default ``'active'``).

        Returns:
            List of Session objects.
        """
        rows = self._db.fetchall(
            """
            SELECT * FROM sessions
            WHERE tenant_id=? AND status=?
            ORDER BY last_activity DESC
            LIMIT ?
            """,
            (self.tenant_id, status, limit),
        )
        return [self._row_to_session(r) for r in rows]

    def archive_session(self, session_id: str) -> None:
        """Mark a session as archived.

        Args:
            session_id: The session to archive.
        """
        with self._db.write() as conn:
            conn.execute(
                """
                UPDATE sessions SET status='archived'
                WHERE session_id=? AND tenant_id=?
                """,
                (session_id, self.tenant_id),
            )

    def delete_session(self, session_id: str) -> None:
        """Delete a session and all its turns (cascade).

        Only deletes turns belonging to sessions owned by the current tenant
        to prevent cross-tenant data loss.

        Args:
            session_id: The session to delete.
        """
        with self._db.write() as conn:
            # Delete turns first (FTS triggers will fire) — with tenant guard
            conn.execute(
                """DELETE FROM turns WHERE session_id=? AND EXISTS (
                    SELECT 1 FROM sessions WHERE session_id=? AND tenant_id=?
                )""",
                (session_id, session_id, self.tenant_id),
            )
            conn.execute(
                "DELETE FROM sessions WHERE session_id=? AND tenant_id=?",
                (session_id, self.tenant_id),
            )

    # ------------------------------------------------------------------
    # Turn CRUD
    # ------------------------------------------------------------------

    def add_turn(
        self,
        session_id: str,
        role: str,
        content: str,
        metadata: dict | None = None,
        tokens_used: int = 0,
        cost_usd: float = 0.0,
    ) -> Turn:
        """Append a turn to a session and update session counters.

        Args:
            session_id: Parent session.
            role: One of ``'user'``, ``'assistant'``, ``'tool'``.
            content: Message content.
            metadata: Arbitrary metadata dict.
            tokens_used: Token count for this turn.
            cost_usd: Cost incurred for this turn.

        Returns:
            The newly created Turn.
        """
        now = datetime.now(timezone.utc).timestamp()
        turn_id = str(uuid4())
        with self._db.write() as conn:
            # Verify session belongs to current tenant before inserting
            check = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id=? AND tenant_id=?",
                (session_id, self.tenant_id),
            ).fetchone()
            if not check:
                raise ValueError(
                    f"Session {session_id} not found for tenant {self.tenant_id}"
                )
            conn.execute(
                """
                INSERT INTO turns
                    (turn_id, session_id, role, content, timestamp,
                     metadata, tokens_used, cost_usd)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    session_id,
                    role,
                    content,
                    now,
                    json.dumps(metadata or {}),
                    tokens_used,
                    cost_usd,
                ),
            )
            conn.execute(
                """
                UPDATE sessions
                SET last_activity = ?, message_count = message_count + 1
                WHERE session_id = ? AND tenant_id = ?
                """,
                (now, session_id, self.tenant_id),
            )
        return Turn(
            turn_id=turn_id,
            session_id=session_id,
            role=role,
            content=content,
            timestamp=now,
            metadata=metadata or {},
            tokens_used=tokens_used,
            cost_usd=cost_usd,
        )

    def get_turns(
        self, session_id: str, limit: int = 50, offset: int = 0
    ) -> list[Turn]:
        """Get turns for a session in chronological order.

        Args:
            session_id: Parent session.
            limit: Max turns to return.
            offset: Skip this many turns from the start.

        Returns:
            List of Turn objects ordered by timestamp ASC.
        """
        rows = self._db.fetchall(
            """
            SELECT t.* FROM turns t
            JOIN sessions s ON s.session_id = t.session_id
            WHERE t.session_id=? AND s.tenant_id=?
            ORDER BY t.timestamp ASC
            LIMIT ? OFFSET ?
            """,
            (session_id, self.tenant_id, limit, offset),
        )
        return [self._row_to_turn(r) for r in rows]

    def recent_turns(self, session_id: str, n: int = 10) -> list[Turn]:
        """Get the *n* most recent turns (newest first, then reversed to chronological).

        Args:
            session_id: Parent session.
            n: Number of recent turns.

        Returns:
            List of Turn objects in chronological order.
        """
        rows = self._db.fetchall(
            """
            SELECT t.* FROM turns t
            JOIN sessions s ON s.session_id = t.session_id
            WHERE t.session_id=? AND s.tenant_id=?
            ORDER BY t.timestamp DESC
            LIMIT ?
            """,
            (session_id, self.tenant_id, n),
        )
        turns = [self._row_to_turn(r) for r in rows]
        turns.reverse()
        return turns
