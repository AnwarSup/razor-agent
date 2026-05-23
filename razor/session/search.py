"""Session search — full-text search over turn content using FTS5."""

from __future__ import annotations

from dataclasses import dataclass

from razor.session.manager import Session, SessionManager, Turn


@dataclass
class SearchResult:
    """A single search hit with snippet and ranking score."""

    session_id: str
    session_title: str
    turn_id: str
    role: str
    content_snippet: str
    score: float
    timestamp: float


class SessionSearch:
    """Full-text search across session turns.

    Uses FTS5 when available, falling back to LIKE queries.
    All searches are scoped to the manager's current tenant.
    """

    def __init__(self, manager: SessionManager) -> None:
        """Attach to an existing SessionManager.

        Args:
            manager: The SessionManager instance to search against.
        """
        self._manager = manager

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        limit: int = 5,
        tenant_id: str | None = None,
    ) -> list[SearchResult]:
        """Full-text search across all turns for the current tenant.

        Args:
            query: Search terms.
            limit: Maximum results to return.
            tenant_id: Override tenant filter (optional).

        Returns:
            List of SearchResult ordered by relevance (best first).
        """
        tid = tenant_id or self._manager.tenant_id
        if self._manager.fts5_available:
            return self._search_fts5(query, limit, tid)
        return self._search_like(query, limit, tid)

    def search_in_session(
        self, session_id: str, query: str, limit: int = 10
    ) -> list[Turn]:
        """Search for turns matching *query* within a single session.

        Args:
            session_id: The session to search within.
            query: Search terms.
            limit: Maximum results.

        Returns:
            List of Turn objects matching the query, newest first.
        """
        if self._manager.fts5_available:
            return self._search_in_session_fts5(session_id, query, limit)
        return self._search_in_session_like(session_id, query, limit)

    def browse_recent(self, limit: int = 10) -> list[Session]:
        """Return the most recently active sessions.

        Args:
            limit: Maximum sessions to return.

        Returns:
            List of Session ordered by last_activity DESC.
        """
        return self._manager.list_sessions(limit=limit, status="active")

    # ------------------------------------------------------------------
    # FTS5 implementation
    # ------------------------------------------------------------------

    def _search_fts5(
        self, query: str, limit: int, tenant_id: str
    ) -> list[SearchResult]:
        """Search using FTS5 MATCH with snippet() and rank."""
        safe_query = self._sanitize_fts5(query)
        if not safe_query:
            return []
        try:
            rows = self._manager._db.fetchall(
                """
                SELECT
                    t.session_id, s.title, t.turn_id, t.role,
                    snippet(turns_fts, 0, '<b>', '</b>', '…', 32) AS snip,
                    rank, t.timestamp
                FROM turns_fts
                JOIN turns t ON t.rowid = turns_fts.rowid
                JOIN sessions s ON s.session_id = t.session_id
                WHERE turns_fts MATCH ?
                  AND s.tenant_id = ?
                ORDER BY rank
                LIMIT ?
                """,
                (safe_query, tenant_id, limit),
            )
            return [
                SearchResult(
                    session_id=r["session_id"],
                    session_title=r["title"] or "",
                    turn_id=r["turn_id"],
                    role=r["role"],
                    content_snippet=r["snip"] or "",
                    score=-r["rank"],  # rank is negative (lower=better)
                    timestamp=r["timestamp"],
                )
                for r in rows
            ]
        except Exception:
            # Fallback if FTS5 MATCH fails at query time
            return self._search_like(query, limit, tenant_id)

    def _search_in_session_fts5(
        self, session_id: str, query: str, limit: int
    ) -> list[Turn]:
        """FTS5 search scoped to a single session with tenant isolation."""
        safe_query = self._sanitize_fts5(query)
        if not safe_query:
            return []
        try:
            rows = self._manager._db.fetchall(
                """
                SELECT t.*
                FROM turns_fts
                JOIN turns t ON t.rowid = turns_fts.rowid
                JOIN sessions s ON s.session_id = t.session_id
                WHERE turns_fts MATCH ?
                  AND t.session_id = ?
                  AND s.tenant_id = ?
                ORDER BY t.timestamp DESC
                LIMIT ?
                """,
                (safe_query, session_id, self._manager.tenant_id, limit),
            )
            return [self._manager._row_to_turn(r) for r in rows]
        except Exception:
            return self._search_in_session_like(session_id, query, limit)

    # ------------------------------------------------------------------
    # LIKE fallback
    # ------------------------------------------------------------------

    def _search_like(
        self, query: str, limit: int, tenant_id: str
    ) -> list[SearchResult]:
        """Fallback LIKE-based search."""
        safe_query = query.replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{safe_query}%"
        rows = self._manager._db.fetchall(
            """
            SELECT t.session_id, s.title, t.turn_id, t.role,
                   t.content, t.timestamp
            FROM turns t
            JOIN sessions s ON s.session_id = t.session_id
            WHERE t.content LIKE ? ESCAPE '\\' COLLATE NOCASE
              AND s.tenant_id = ?
            ORDER BY t.timestamp DESC
            LIMIT ?
            """,
            (pattern, tenant_id, limit),
        )
        results: list[SearchResult] = []
        for r in rows:
            snippet = self._make_snippet(r["content"], query)
            results.append(
                SearchResult(
                    session_id=r["session_id"],
                    session_title=r["title"] or "",
                    turn_id=r["turn_id"],
                    role=r["role"],
                    content_snippet=snippet,
                    score=1.0,
                    timestamp=r["timestamp"],
                )
            )
        return results

    def _search_in_session_like(
        self, session_id: str, query: str, limit: int
    ) -> list[Turn]:
        """Fallback LIKE search within a session with tenant isolation."""
        safe_query = query.replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{safe_query}%"
        rows = self._manager._db.fetchall(
            """
            SELECT t.* FROM turns t
            JOIN sessions s ON s.session_id = t.session_id
            WHERE t.session_id=? AND t.content LIKE ? ESCAPE '\\' COLLATE NOCASE
              AND s.tenant_id = ?
            ORDER BY t.timestamp DESC
            LIMIT ?
            """,
            (session_id, pattern, self._manager.tenant_id, limit),
        )
        return [self._manager._row_to_turn(r) for r in rows]

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------

    @staticmethod
    def _sanitize_fts5(query: str) -> str:
        """Escape special FTS5 characters and build a safe query.

        Strips FTS5 operators and wraps tokens in double-quotes to prevent
        boolean keyword interpretation (AND, OR, NOT) and the ``-`` prefix
        operator from changing query semantics.
        """
        # Remove FTS5 operators that could cause syntax errors
        for ch in ['"', "'", "(", ")", "{", "}", ":", "^", "~", "*", "-"]:
            query = query.replace(ch, " ")
        tokens = query.split()
        if not tokens:
            return ""
        # Wrap each token in double-quotes for literal matching — prevents
        # AND/OR/NOT from being interpreted as boolean operators.
        return " ".join(f'"{t}"' for t in tokens)

    @staticmethod
    def _make_snippet(content: str, query: str, context: int = 80) -> str:
        """Create a simple snippet around the first match of *query*."""
        idx = content.lower().find(query.lower())
        if idx == -1:
            return content[: context * 2] + ("…" if len(content) > context * 2 else "")
        start = max(0, idx - context)
        end = min(len(content), idx + len(query) + context)
        snippet = content[start:end]
        if start > 0:
            snippet = "…" + snippet
        if end < len(content):
            snippet = snippet + "…"
        return snippet
