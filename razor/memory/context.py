"""RazorContext — persistent project/workspace memory."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from razor.db import SafeDB


@dataclass
class FileEntry:
    path: str
    size: int
    mtime: float
    content_hash: str
    language: str = ""
    summary: str = ""


@dataclass
class ProjectSnapshot:
    workspace_id: str
    root_path: str
    file_count: int
    file_entries: list[FileEntry]
    dependencies: list[str]
    constraints: dict[str, Any]
    created_at: str
    updated_at: str


class RazorContext:
    """Persistent project memory: file index, dependency graph, constraints."""

    MAX_FILE_SIZE = 512 * 1024  # 512KB
    IGNORE_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", "dist", "build"}
    CODE_EXTS = {".py", ".js", ".ts", ".go", ".rs", ".java", ".c", ".cpp", ".h",
                 ".yaml", ".yml", ".toml", ".json", ".md", ".txt", ".sh"}

    def __init__(self, db_path: str = "~/.config/razor/context.db"):
        self._db = SafeDB(db_path)
        self._init_db()

    def _init_db(self) -> None:
        with self._db.write() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS workspaces (
                    workspace_id TEXT PRIMARY KEY,
                    root_path TEXT,
                    constraints TEXT,
                    created_at TEXT,
                    updated_at TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS file_index (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT,
                    path TEXT,
                    size INTEGER,
                    mtime REAL,
                    content_hash TEXT,
                    language TEXT,
                    summary TEXT,
                    indexed_at TEXT,
                    UNIQUE(workspace_id, path)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS workspace_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT,
                    key TEXT,
                    value TEXT,
                    updated_at TEXT,
                    UNIQUE(workspace_id, key)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ctx_ws ON file_index(workspace_id)")
            conn.commit()

    def workspace_id(self, root_path: str) -> str:
        return hashlib.sha1(str(Path(root_path).resolve()).encode()).hexdigest()[:16]

    def index(self, root_path: str, force: bool = False) -> ProjectSnapshot:
        """Scan workspace and build/update file index."""
        root = Path(root_path).resolve()
        ws_id = self.workspace_id(str(root))
        now = datetime.now(timezone.utc).isoformat()

        existing = self._load_index(ws_id)
        existing_map = {e.path: e for e in existing}

        entries: list[FileEntry] = []
        for fpath in self._walk(root):
            try:
                stat = fpath.stat()
                mtime = stat.st_mtime
                size = stat.st_size
                rel = str(fpath.relative_to(root))

                old = existing_map.get(rel)
                if old and abs(old.mtime - mtime) < 0.01 and not force:
                    entries.append(old)
                    continue

                content_hash = self._hash_file(fpath)
                lang = fpath.suffix.lstrip(".") or "unknown"
                entries.append(FileEntry(
                    path=rel, size=size, mtime=mtime,
                    content_hash=content_hash, language=lang,
                ))
            except (PermissionError, OSError):
                continue

        self._save_index(ws_id, str(root), entries, now)
        deps = self._detect_deps(root)

        return ProjectSnapshot(
            workspace_id=ws_id,
            root_path=str(root),
            file_count=len(entries),
            file_entries=entries,
            dependencies=deps,
            constraints={},
            created_at=now,
            updated_at=now,
        )

    def delta(self, root_path: str) -> dict[str, Any]:
        """Return changed/new/deleted files since last index."""
        root = Path(root_path).resolve()
        ws_id = self.workspace_id(str(root))
        existing = self._load_index(ws_id)
        existing_map = {e.path: e for e in existing}

        changed, new, deleted = [], [], []
        for fpath in self._walk(root):
            rel = str(fpath.relative_to(root))
            try:
                mtime = fpath.stat().st_mtime
                old = existing_map.get(rel)
                if not old:
                    new.append(rel)
                elif abs(old.mtime - mtime) > 0.01:
                    changed.append(rel)
            except OSError:
                continue

        current_paths = {str(fpath.relative_to(root)) for fpath in self._walk(root)}
        deleted = [p for p in existing_map if p not in current_paths]

        return {"changed": changed, "new": new, "deleted": deleted,
                "total_tracked": len(existing), "delta_count": len(changed) + len(new) + len(deleted)}

    def set_note(self, root_path: str, key: str, value: str) -> None:
        ws_id = self.workspace_id(root_path)
        now = datetime.now(timezone.utc).isoformat()
        with self._db.write() as conn:
            conn.execute("""
                INSERT INTO workspace_notes (workspace_id, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(workspace_id, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """, (ws_id, key, value, now))

    def get_note(self, root_path: str, key: str) -> str | None:
        ws_id = self.workspace_id(root_path)
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT value FROM workspace_notes WHERE workspace_id=? AND key=?",
                (ws_id, key)
            ).fetchone()
        return row[0] if row else None

    def summary(self, root_path: str) -> dict[str, Any]:
        ws_id = self.workspace_id(root_path)
        entries = self._load_index(ws_id)
        by_lang: dict[str, int] = {}
        for e in entries:
            by_lang[e.language] = by_lang.get(e.language, 0) + 1
        return {
            "workspace_id": ws_id,
            "root_path": root_path,
            "file_count": len(entries),
            "languages": by_lang,
            "total_size_bytes": sum(e.size for e in entries),
        }

    # --- private ---

    def _walk(self, root: Path):
        for fpath in root.rglob("*"):
            if fpath.is_file() and not any(d in fpath.parts for d in self.IGNORE_DIRS):
                if fpath.suffix in self.CODE_EXTS and fpath.stat().st_size <= self.MAX_FILE_SIZE:
                    yield fpath

    def _hash_file(self, fpath: Path) -> str:
        h = hashlib.sha1()
        with open(fpath, "rb") as f:
            h.update(f.read(65536))
        return h.hexdigest()[:12]

    def _detect_deps(self, root: Path) -> list[str]:
        deps = []
        for candidate in ["pyproject.toml", "requirements.txt", "package.json", "go.mod", "Cargo.toml"]:
            if (root / candidate).exists():
                deps.append(candidate)
        return deps

    def _save_index(self, ws_id: str, root: str, entries: list[FileEntry], now: str) -> None:
        with self._db.write() as conn:
            conn.execute("""
                INSERT INTO workspaces (workspace_id, root_path, constraints, created_at, updated_at)
                VALUES (?, ?, '{}', ?, ?)
                ON CONFLICT(workspace_id) DO UPDATE SET root_path=excluded.root_path, updated_at=excluded.updated_at
            """, (ws_id, root, now, now))
            for e in entries:
                conn.execute("""
                    INSERT INTO file_index (workspace_id, path, size, mtime, content_hash, language, summary, indexed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(workspace_id, path) DO UPDATE SET
                        size=excluded.size, mtime=excluded.mtime, content_hash=excluded.content_hash,
                        language=excluded.language, indexed_at=excluded.indexed_at
                """, (ws_id, e.path, e.size, e.mtime, e.content_hash, e.language, e.summary, now))

    def _load_index(self, ws_id: str) -> list[FileEntry]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT path, size, mtime, content_hash, language, summary FROM file_index WHERE workspace_id=?",
                (ws_id,)
            ).fetchall()
        return [FileEntry(path=r[0], size=r[1], mtime=r[2],
                          content_hash=r[3], language=r[4], summary=r[5])
                for r in rows]
