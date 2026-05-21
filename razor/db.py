"""SafeDB — thread-safe SQLite wrapper with WAL mode and per-path locking."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator


# Global registry: one lock per DB file path
_locks: dict[str, threading.Lock] = {}
_locks_meta = threading.Lock()


def _get_lock(path: str) -> threading.Lock:
    with _locks_meta:
        if path not in _locks:
            _locks[path] = threading.Lock()
        return _locks[path]


class SafeDB:
    """
    Thread-safe SQLite connection manager.

    - WAL mode enabled on first connect (safe for concurrent readers + one writer)
    - Per-path threading.Lock serialises all writes
    - Context manager yields a live connection; commits on exit, rolls back on error
    """

    def __init__(self, db_path: str | Path, timeout: float = 30.0):
        self.db_path = str(Path(db_path).expanduser())
        self._timeout = timeout
        self._lock = _get_lock(self.db_path)
        self._init_wal()

    def _init_wal(self) -> None:
        """Enable WAL mode once at startup."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path, timeout=self._timeout) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.commit()
        try:
            Path(self.db_path).chmod(0o600)
        except OSError:
            pass

    @contextmanager
    def write(self) -> Generator[sqlite3.Connection, None, None]:
        """Acquire write lock, yield connection, auto-commit or rollback."""
        with self._lock:
            conn = sqlite3.connect(self.db_path, timeout=self._timeout)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    @contextmanager
    def read(self) -> Generator[sqlite3.Connection, None, None]:
        """Read-only connection — no lock needed with WAL."""
        conn = sqlite3.connect(
            f"file:{self.db_path}?mode=ro",
            uri=True,
            timeout=self._timeout,
        )
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def execute(self, sql: str, params: tuple = ()) -> list[Any]:
        """Quick write helper — acquire lock, execute, return lastrowid."""
        with self.write() as conn:
            cur = conn.execute(sql, params)
            return cur.fetchall()

    def fetchall(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        """Quick read helper."""
        with self.read() as conn:
            return conn.execute(sql, params).fetchall()
