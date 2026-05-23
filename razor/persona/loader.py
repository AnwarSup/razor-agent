"""Persona loader — load/save identity from YAML or JSON files."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from razor.persona.identity import Identity, default_identity


def load_persona(path: str | Path) -> Identity:
    """Load identity from a YAML or JSON file.

    Supports:
    - .yaml / .yml files (requires PyYAML)
    - .json files
    - Directory with persona.yaml / persona.json / persona.yml

    Falls back to default_identity() if file not found.
    """
    path = Path(path)

    # If directory, look for persona file
    if path.is_dir():
        for name in ("persona.yaml", "persona.yml", "persona.json"):
            candidate = path / name
            if candidate.exists():
                path = candidate
                break
        else:
            return default_identity()

    if not path.exists():
        return default_identity()

    data = _read_file(path)
    if not data:
        return default_identity()

    return Identity.from_dict(data)


def save_persona(identity: Identity, path: str | Path) -> Path:
    """Save identity to a JSON file.

    Args:
        identity: Identity to save
        path: Output file path (.json or directory)

    Returns:
        Path to saved file
    """
    path = Path(path)

    if path.is_dir():
        path = path / "persona.json"

    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(identity.describe(), f, indent=2, ensure_ascii=False)

    return path


def _read_file(path: Path) -> dict[str, Any] | None:
    """Read and parse a persona file."""
    suffix = path.suffix.lower()

    try:
        if suffix in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError:
                # Fall back to JSON if PyYAML not installed
                return None
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
                return data if isinstance(data, dict) else None
        elif suffix == ".json":
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else None
        else:
            # Try JSON first, then YAML
            text = path.read_text(encoding="utf-8")
            try:
                data = json.loads(text)
                return data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                try:
                    import yaml
                    data = yaml.safe_load(text)
                    return data if isinstance(data, dict) else None
                except ImportError:
                    return None
    except (OSError, json.JSONDecodeError, Exception):
        return None
