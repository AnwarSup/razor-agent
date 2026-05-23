#!/usr/bin/env python3
"""Bump version in pyproject.toml.

Usage: python scripts/bump_version.py [major|minor|patch]
"""

from __future__ import annotations

import re
import sys


def bump(version: str, part: str) -> str:
    major, minor, patch = (int(x) for x in version.split("."))
    if part == "major":
        return f"{major + 1}.0.0"
    elif part == "minor":
        return f"{major}.{minor + 1}.0"
    elif part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    else:
        raise ValueError(f"Unknown part: {part}")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("major", "minor", "patch"):
        print("Usage: python scripts/bump_version.py [major|minor|patch]")
        sys.exit(1)

    part = sys.argv[1]
    pyproject = open("pyproject.toml").read()

    match = re.search(r'version\s*=\s*"(\d+\.\d+\.\d+)"', pyproject)
    if not match:
        print("ERROR: Could not find version in pyproject.toml")
        sys.exit(1)

    old = match.group(1)
    new = bump(old, part)

    result = pyproject.replace(f'version = "{old}"', f'version = "{new}"', 1)
    with open("pyproject.toml", "w") as f:
        f.write(result)

    print(f"✅ Version bumped: {old} → {new}")


if __name__ == "__main__":
    main()
