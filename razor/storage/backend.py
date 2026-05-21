"""Storage backend abstraction — SQLite + PostgreSQL pluggable."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any

from razor.db import SafeDB


class Backend:
    """Abstract storage backend."""

    def __init__(self, url: str | None = None):
        self.url = url or os.environ.get("DATABASE_URL", "sqlite:///~/.config/razor/saas.db")
        self.kind = "postgres" if self.url.startswith("postgres") else "sqlite"
        self._safe: SafeDB | None = None
        self._pg_pool = None
        if self.kind == "sqlite":
            path = self.url.replace("sqlite:///", "")
            self._safe = SafeDB(path)
        else:
            self._init_pg()

    def _init_pg(self) -> None:
        try:
            import psycopg2.pool  # type: ignore
            self._pg_pool = psycopg2.pool.ThreadedConnectionPool(1, 10, self.url)
        except ImportError:
            raise RuntimeError("psycopg2-binary required for postgres backend")

    @contextmanager
    def write(self):
        if self.kind == "sqlite":
            with self._safe.write() as conn:
                yield conn
        else:
            conn = self._pg_pool.getconn()
            try:
                yield conn
                conn.commit()
            finally:
                self._pg_pool.putconn(conn)

    @contextmanager
    def read(self):
        if self.kind == "sqlite":
            with self._safe.read() as conn:
                yield conn
        else:
            conn = self._pg_pool.getconn()
            try:
                yield conn
            finally:
                self._pg_pool.putconn(conn)

    def placeholder(self) -> str:
        return "?" if self.kind == "sqlite" else "%s"
