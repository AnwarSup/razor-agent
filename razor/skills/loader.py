"""File-based skill loader: scans directories for SKILL.md files with YAML frontmatter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from razor.skills.matcher import TriggerMatcher


@dataclass
class SkillDefinition:
    """A skill loaded from a SKILL.md file with YAML frontmatter.

    Attributes:
        name: Unique skill identifier (from frontmatter or directory name).
        description: Human-readable description.
        triggers: List of trigger keywords/phrases for matching.
        tags: List of tags for categorization.
        category: Skill category (e.g. 'coding', 'analysis').
        content: Full markdown body (after frontmatter).
        path: Path to the SKILL.md file.
        frontmatter: Raw parsed frontmatter dict.
        confidence_threshold: Minimum match score to consider this skill relevant.
    """

    name: str
    description: str
    triggers: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    category: str = ""
    content: str = ""
    path: Path = field(default_factory=lambda: Path("."))
    frontmatter: dict[str, Any] = field(default_factory=dict)
    confidence_threshold: float = 0.5


class SkillLoader:
    """Scans directories for SKILL.md files, parses YAML frontmatter, and provides
    trigger-based skill matching.

    Usage::

        loader = SkillLoader()
        loader.load_all()
        matches = loader.find_matching("help me scrape a website")
    """

    def __init__(self, skills_dirs: list[Path] | None = None) -> None:
        """Initialize the skill loader.

        Args:
            skills_dirs: Directories to scan for SKILL.md files.
                Defaults to [Path('skills'), Path.home() / '.razor' / 'skills'].
        """
        if skills_dirs is not None:
            self._skills_dirs = [Path(d) for d in skills_dirs]
        else:
            self._skills_dirs = [Path("skills"), Path.home() / ".razor" / "skills"]
        self._skills: dict[str, SkillDefinition] = {}
        self._matcher = TriggerMatcher()

    def load_all(self) -> dict[str, SkillDefinition]:
        """Scan all configured directories and load SKILL.md files.

        Returns:
            Dict mapping skill name to SkillDefinition.
        """
        self._skills.clear()
        for skills_dir in self._skills_dirs:
            if not skills_dir.is_dir():
                continue
            for skill_md in skills_dir.rglob("SKILL.md"):
                try:
                    skill = self._parse_skill_file(skill_md)
                    if skill and skill.name:
                        self._skills[skill.name] = skill
                except Exception:
                    # Graceful skip of malformed files
                    continue
        return dict(self._skills)

    def find_matching(
        self, user_input: str, top_k: int = 3
    ) -> list[tuple[SkillDefinition, float]]:
        """Find skills matching the user input by trigger keywords.

        Args:
            user_input: Raw user input text.
            top_k: Maximum number of results to return.

        Returns:
            List of (SkillDefinition, score) tuples sorted by score descending.
        """
        scored: list[tuple[SkillDefinition, float]] = []
        for skill in self._skills.values():
            score = self._matcher.score_match(user_input, skill)
            if score > 0.0:
                scored.append((skill, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def get(self, name: str) -> SkillDefinition | None:
        """Get a skill by name.

        Args:
            name: Skill name identifier.

        Returns:
            SkillDefinition if found, else None.
        """
        return self._skills.get(name)

    def list_skills(self) -> list[str]:
        """List all loaded skill names.

        Returns:
            Sorted list of skill name strings.
        """
        return sorted(self._skills.keys())

    def reload(self) -> dict[str, SkillDefinition]:
        """Re-scan all directories and reload skills.

        Returns:
            Updated dict of skill name to SkillDefinition.
        """
        return self.load_all()

    def _parse_skill_file(self, path: Path) -> SkillDefinition | None:
        """Parse a SKILL.md file with YAML frontmatter.

        Tries python-frontmatter first, then pyyaml, then manual key:value parsing.

        Args:
            path: Path to the SKILL.md file.

        Returns:
            SkillDefinition or None if parsing fails.
        """
        raw = path.read_text(encoding="utf-8")
        frontmatter, body = self._extract_frontmatter(raw)

        if not frontmatter:
            return None

        name = str(frontmatter.get("name", path.parent.name))
        description = str(frontmatter.get("description", ""))
        triggers = [t.lower().strip() for t in self._to_str_list(frontmatter.get("triggers", [])) if t.strip()]
        tags = [t.lower().strip() for t in self._to_str_list(frontmatter.get("tags", [])) if t.strip()]
        category = str(frontmatter.get("category", ""))
        confidence = max(0.0, min(float(frontmatter.get("confidence_threshold", 0.5)), 1.0))

        return SkillDefinition(
            name=name,
            description=description,
            triggers=triggers,
            tags=tags,
            category=category,
            content=body.strip(),
            path=path,
            frontmatter=frontmatter,
            confidence_threshold=confidence,
        )

    def _extract_frontmatter(self, raw: str) -> tuple[dict[str, Any], str]:
        """Extract YAML frontmatter and body from markdown content.

        Uses python-frontmatter if available, then pyyaml, then manual parsing.

        Args:
            raw: Raw file content.

        Returns:
            Tuple of (frontmatter_dict, body_string).
        """
        # Strategy 1: python-frontmatter
        try:
            import frontmatter  # type: ignore[import-untyped]

            post = frontmatter.loads(raw)
            return dict(post.metadata), post.content
        except Exception:
            pass

        # Strategy 2: pyyaml with manual --- splitting
        try:
            import yaml

            fm, body = self._split_frontmatter(raw)
            if fm:
                parsed = yaml.safe_load(fm)
                if isinstance(parsed, dict):
                    return parsed, body
        except Exception:
            pass

        # Strategy 3: manual key:value fallback
        fm, body = self._split_frontmatter(raw)
        if fm:
            return self._manual_parse_yaml(fm), body

        return {}, raw

    @staticmethod
    def _split_frontmatter(raw: str) -> tuple[str, str]:
        """Split raw text into frontmatter string and body at --- delimiters.

        Handles both flush (``---``) and indented (``  ---``) delimiters.

        Args:
            raw: Raw file content.

        Returns:
            Tuple of (frontmatter_text, body_text). Frontmatter is empty string if
            no delimiters found.
        """
        stripped = raw.lstrip()
        if not stripped.startswith("---"):
            return "", raw

        # Find the closing --- (may be indented)
        end_match = re.search(r"\n\s*---\s*\n", stripped[3:])
        if not end_match:
            return "", raw

        fm_text = stripped[3 : 3 + end_match.start()]
        body = stripped[3 + end_match.end() :]
        return fm_text, body

    @staticmethod
    def _manual_parse_yaml(text: str) -> dict[str, Any]:
        """Minimal YAML-like parser for key: value and key: [list] without pyyaml.

        Args:
            text: YAML-like text (frontmatter body between --- delimiters).

        Returns:
            Parsed dict. Lists are handled for simple [a, b, c] syntax.
        """
        result: dict[str, Any] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip()
            if not key:
                continue

            # Handle list values: [a, b, c]
            if value.startswith("[") and value.endswith("]"):
                inner = value[1:-1].strip()
                if inner:
                    items = [v.strip().strip("\"'") for v in inner.split(",")]
                    result[key] = items
                else:
                    result[key] = []
            # Handle quoted strings
            elif (value.startswith('"') and value.endswith('"')) or (
                value.startswith("'") and value.endswith("'")
            ):
                result[key] = value[1:-1]
            # Handle numbers
            elif value.replace(".", "", 1).isdigit():
                result[key] = float(value) if "." in value else int(value)
            # Handle booleans
            elif value.lower() in ("true", "yes"):
                result[key] = True
            elif value.lower() in ("false", "no"):
                result[key] = False
            else:
                result[key] = value

        return result

    @staticmethod
    def _to_str_list(value: Any) -> list[str]:
        """Coerce a value to a list of strings.

        Args:
            value: Could be a list, string, or other type.

        Returns:
            List of string values.
        """
        if isinstance(value, list):
            return [str(v) for v in value]
        if isinstance(value, str):
            return [s.strip() for s in value.split(",") if s.strip()]
        return []
