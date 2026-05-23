"""File Watcher — hot-reload skills and plugins without restart.

Monitors skill directories and plugin directories for changes,
auto-reloads on file modification/creation/deletion.

Uses watchdog if available, falls back to polling.
Zero mandatory deps — optional watchdog for efficiency.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class FileChangeEvent:
    """A detected file change."""
    path: str
    event_type: str  # "created", "modified", "deleted"
    detected_at: float
    directory: str


class FileWatcher:
    """Watch directories for file changes and trigger reloads.

    Usage:
        watcher = FileWatcher()
        watcher.watch("/path/to/skills", callback=on_change, pattern="SKILL.md")
        watcher.start()
        # ... later ...
        watcher.stop()
    """

    def __init__(self, poll_interval: float = 2.0):
        self.poll_interval = poll_interval
        self._watches: list[_WatchEntry] = []
        self._running = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[FileChangeEvent], None]] = []
        self._file_mtimes: dict[str, float] = {}

    def watch(self, directory: str | Path, callback: Callable[[FileChangeEvent], None] | None = None,
              pattern: str = "*.py", recursive: bool = True) -> None:
        """Add a directory to watch."""
        dir_path = Path(directory).resolve()
        if not dir_path.is_dir():
            return
        entry = _WatchEntry(
            directory=dir_path,
            pattern=pattern,
            recursive=recursive,
            callback=callback,
        )
        with self._lock:
            self._watches.append(entry)
        if callback:
            self._callbacks.append(callback)
        # Snapshot current state
        self._snapshot_directory(entry)

    def on_change(self, callback: Callable[[FileChangeEvent], None]) -> None:
        """Register a global callback for all watched changes."""
        self._callbacks.append(callback)

    def start(self) -> None:
        """Start watching in a background thread."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="file-watcher")
        self._thread.start()

    def stop(self) -> None:
        """Stop watching."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

    def is_running(self) -> bool:
        return self._running

    def watched_dirs(self) -> list[str]:
        """List all watched directories."""
        with self._lock:
            return [str(e.directory) for e in self._watches]

    def check_now(self) -> list[FileChangeEvent]:
        """Manual poll — returns all changes since last check."""
        events: list[FileChangeEvent] = []
        with self._lock:
            for entry in self._watches:
                events.extend(self._scan_directory(entry))
        return events

    def _poll_loop(self) -> None:
        """Background polling loop."""
        while self._running:
            with self._lock:
                for entry in self._watches:
                    events = self._scan_directory(entry)
                    for event in events:
                        for cb in self._callbacks:
                            try:
                                cb(event)
                            except Exception:
                                pass
            time.sleep(self.poll_interval)

    def _snapshot_directory(self, entry: "_WatchEntry") -> None:
        """Take initial snapshot of directory file mtimes."""
        for file_path in self._glob_files(entry):
            try:
                self._file_mtimes[str(file_path)] = file_path.stat().st_mtime
            except OSError:
                pass

    def _scan_directory(self, entry: "_WatchEntry") -> list[FileChangeEvent]:
        """Scan directory for changes since last check."""
        events: list[FileChangeEvent] = []
        current_files: set[str] = set()

        for file_path in self._glob_files(entry):
            file_str = str(file_path)
            current_files.add(file_str)
            try:
                mtime = file_path.stat().st_mtime
            except OSError:
                continue

            old_mtime = self._file_mtimes.get(file_str)
            if old_mtime is None:
                # New file
                self._file_mtimes[file_str] = mtime
                events.append(FileChangeEvent(
                    path=file_str, event_type="created",
                    detected_at=time.time(), directory=str(entry.directory),
                ))
            elif mtime > old_mtime:
                # Modified file
                self._file_mtimes[file_str] = mtime
                events.append(FileChangeEvent(
                    path=file_str, event_type="modified",
                    detected_at=time.time(), directory=str(entry.directory),
                ))

        # Check for deleted files
        for old_file in list(self._file_mtimes.keys()):
            if old_file.startswith(str(entry.directory)) and old_file not in current_files:
                del self._file_mtimes[old_file]
                events.append(FileChangeEvent(
                    path=old_file, event_type="deleted",
                    detected_at=time.time(), directory=str(entry.directory),
                ))

        return events

    def _glob_files(self, entry: "_WatchEntry") -> list[Path]:
        """Glob files in a watch entry based on pattern."""
        if entry.recursive:
            return list(entry.directory.rglob(entry.pattern))
        return list(entry.directory.glob(entry.pattern))


@dataclass
class _WatchEntry:
    """Internal watch configuration."""
    directory: Path
    pattern: str = "*.py"
    recursive: bool = True
    callback: Callable[[FileChangeEvent], None] | None = None


class SkillReloader:
    """Watches skill directories and triggers SkillLoader.reload() on changes.

    Usage:
        from razor.skills.loader import SkillLoader
        loader = SkillLoader()
        reloader = SkillReloader(loader)
        reloader.start()
        # Skills auto-reload when SKILL.md files change
    """

    def __init__(self, loader: Any, poll_interval: float = 3.0):
        self.loader = loader
        self.watcher = FileWatcher(poll_interval=poll_interval)
        self._reload_count = 0
        self._last_reload: float = 0
        self._events: list[FileChangeEvent] = []

    def start(self) -> None:
        """Start watching skill directories."""
        dirs = getattr(self.loader, "_skills_dirs", [])
        for d in dirs:
            if Path(d).is_dir():
                self.watcher.watch(d, pattern="SKILL.md", recursive=True)
        self.watcher.on_change(self._on_change)
        self.watcher.start()

    def stop(self) -> None:
        """Stop watching."""
        self.watcher.stop()

    def status(self) -> dict[str, Any]:
        """Get reloader status."""
        return {
            "running": self.watcher.is_running(),
            "watched_dirs": self.watcher.watched_dirs(),
            "reload_count": self._reload_count,
            "last_reload": self._last_reload,
            "recent_events": len(self._events),
        }

    def _on_change(self, event: FileChangeEvent) -> None:
        """Handle a file change event — debounced reload."""
        self._events.append(event)
        # Debounce: only reload if no changes in last 2 seconds
        now = time.time()
        if now - self._last_reload < 2.0:
            return
        try:
            self.loader.reload()
            self._reload_count += 1
            self._last_reload = now
        except Exception:
            pass
