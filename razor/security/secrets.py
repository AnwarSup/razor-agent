"""Local secret storage for Razor Agent.

Secrets are stored outside git-tracked repos, under ~/.config/razor/secrets,
with restrictive permissions. Values must never be printed raw.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SECRET_DIR = Path.home() / ".config" / "razor" / "secrets"

_NAME_RE = re.compile(r"^[a-zA-Z0-9_.-]+$")


def _validate_name(name: str) -> str:
    if not name or not _NAME_RE.match(name):
        raise ValueError("Secret name must use only letters, numbers, dot, dash, underscore")
    return name


def ensure_secret_dir() -> Path:
    SECRET_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(SECRET_DIR, 0o700)
    return SECRET_DIR


def secret_path(name: str) -> Path:
    name = _validate_name(name)
    return ensure_secret_dir() / f"{name}.key"


def write_secret(name: str, value: str) -> Path:
    path = secret_path(name)
    path.write_text(value.strip() + "\n")
    os.chmod(path, 0o600)
    return path


def read_secret(name_or_path: str | None) -> str | None:
    if not name_or_path:
        return None

    raw = str(name_or_path)
    if raw.startswith("env:"):
        return os.environ.get(raw[4:])

    path = Path(raw).expanduser()
    if path.exists():
        return path.read_text().strip()

    by_name = secret_path(raw)
    if by_name.exists():
        return by_name.read_text().strip()

    return None


def delete_secret(name: str) -> bool:
    path = secret_path(name)
    if path.exists():
        path.unlink()
        return True
    return False


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "[redacted]"
    return f"{value[:4]}…{value[-3:]}"
