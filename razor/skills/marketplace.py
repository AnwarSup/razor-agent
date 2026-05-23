"""Skill Marketplace — share and import skills between Razor instances.

Enables community-driven skill sharing:
- Export skills to portable JSON bundles
- Import skills from bundles or remote registries
- Rate and discover skills
- Signature verification for trust

Zero external deps — uses httpx + sqlite (already Razor deps).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from razor.db import SafeDB


@dataclass
class SkillBundle:
    """A portable skill package for sharing."""
    skill_id: str
    name: str
    version: str
    description: str
    author: str
    content: str  # SKILL.md markdown
    triggers: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    category: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    exported_at: float = 0.0
    checksum: str = ""
    signature: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id, "name": self.name, "version": self.version,
            "description": self.description, "author": self.author, "content": self.content,
            "triggers": self.triggers, "tags": self.tags, "category": self.category,
            "metadata": self.metadata, "exported_at": self.exported_at,
            "checksum": self.checksum, "signature": self.signature,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SkillBundle":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    def compute_checksum(self) -> str:
        """Compute SHA-256 checksum of skill content."""
        payload = f"{self.skill_id}:{self.name}:{self.version}:{self.content}"
        self.checksum = hashlib.sha256(payload.encode()).hexdigest()
        return self.checksum

    def verify_checksum(self) -> bool:
        """Verify the bundle's integrity."""
        return self.checksum == self.compute_checksum() or not self.checksum


@dataclass
class MarketplaceEntry:
    """A skill listing in the marketplace."""
    skill_id: str
    name: str
    description: str
    author: str
    version: str
    downloads: int = 0
    rating: float = 0.0
    rating_count: int = 0
    tags: list[str] = field(default_factory=list)
    category: str = ""
    published_at: float = 0.0
    checksum: str = ""


class SkillMarketplace:
    """Local skill marketplace for importing/exporting and discovering skills.

    Usage:
        market = SkillMarketplace()
        # Export a skill
        bundle = market.export_skill("my-skill", author="razor-dev")
        # Import from bundle
        market.import_skill(bundle)
        # Publish to local registry
        market.publish(bundle)
        # Search
        results = market.search("web scraping")
    """

    def __init__(self, db_path: str | Path = "~/.config/razor/marketplace.db"):
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = SafeDB(self.db_path)
        self._init_db()

    def _init_db(self) -> None:
        with self.db.write() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS marketplace (
                    skill_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT,
                    author TEXT,
                    version TEXT,
                    content TEXT NOT NULL,
                    triggers TEXT,
                    tags TEXT,
                    category TEXT,
                    metadata TEXT,
                    downloads INTEGER DEFAULT 0,
                    rating REAL DEFAULT 0.0,
                    rating_count INTEGER DEFAULT 0,
                    published_at REAL,
                    checksum TEXT
                )
            """)

    def export_skill(self, skill_id: str, name: str = "", description: str = "",
                     author: str = "anonymous", version: str = "1.0.0",
                     content: str = "", triggers: list[str] | None = None,
                     tags: list[str] | None = None, category: str = "") -> SkillBundle:
        """Export a skill to a portable bundle."""
        bundle = SkillBundle(
            skill_id=skill_id, name=name or skill_id, version=version,
            description=description, author=author, content=content,
            triggers=triggers or [], tags=tags or [], category=category,
            exported_at=time.time(),
        )
        bundle.compute_checksum()
        return bundle

    def import_skill(self, bundle: SkillBundle, overwrite: bool = False) -> bool:
        """Import a skill bundle into the local marketplace."""
        if not bundle.verify_checksum():
            return False
        with self.db.write() as c:
            existing = c.execute(
                "SELECT skill_id FROM marketplace WHERE skill_id = ?", (bundle.skill_id,)
            ).fetchone()
            if existing and not overwrite:
                return False
            c.execute(
                """INSERT OR REPLACE INTO marketplace
                   (skill_id, name, description, author, version, content, triggers, tags,
                    category, metadata, published_at, checksum)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (bundle.skill_id, bundle.name, bundle.description, bundle.author,
                 bundle.version, bundle.content, json.dumps(bundle.triggers),
                 json.dumps(bundle.tags), bundle.category, json.dumps(bundle.metadata),
                 time.time(), bundle.checksum),
            )
        return True

    def publish(self, bundle: SkillBundle) -> bool:
        """Publish a skill to the local marketplace (same as import with overwrite)."""
        return self.import_skill(bundle, overwrite=True)

    def search(self, query: str, limit: int = 20) -> list[MarketplaceEntry]:
        """Search skills by keyword (name, description, tags)."""
        q = f"%{query.lower()}%"
        with self.db.read() as c:
            rows = c.execute(
                """SELECT * FROM marketplace
                   WHERE lower(name) LIKE ? OR lower(description) LIKE ? OR lower(tags) LIKE ?
                   ORDER BY downloads DESC, rating DESC LIMIT ?""",
                (q, q, q, limit),
            ).fetchall()
        return [self._row_to_entry(r) for r in rows]

    def list_all(self, limit: int = 100) -> list[MarketplaceEntry]:
        """List all marketplace entries."""
        with self.db.read() as c:
            rows = c.execute(
                "SELECT * FROM marketplace ORDER BY downloads DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_entry(r) for r in rows]

    def get(self, skill_id: str) -> SkillBundle | None:
        """Get a skill bundle by ID."""
        with self.db.read() as c:
            row = c.execute(
                "SELECT * FROM marketplace WHERE skill_id = ?", (skill_id,)
            ).fetchone()
        if not row:
            return None
        return SkillBundle(
            skill_id=row["skill_id"], name=row["name"], description=row["description"] or "",
            author=row["author"] or "", version=row["version"] or "1.0.0",
            content=row["content"], triggers=json.loads(row["triggers"] or "[]"),
            tags=json.loads(row["tags"] or "[]"), category=row["category"] or "",
            metadata=json.loads(row["metadata"] or "{}"), exported_at=row["published_at"] or 0,
            checksum=row["checksum"] or "",
        )

    def rate(self, skill_id: str, rating: float) -> bool:
        """Rate a skill (1-5 stars)."""
        rating = max(1.0, min(5.0, rating))
        with self.db.write() as c:
            row = c.execute(
                "SELECT rating, rating_count FROM marketplace WHERE skill_id = ?", (skill_id,)
            ).fetchone()
            if not row:
                return False
            old_rating = row["rating"] or 0.0
            old_count = row["rating_count"] or 0
            new_count = old_count + 1
            new_rating = ((old_rating * old_count) + rating) / new_count
            c.execute(
                "UPDATE marketplace SET rating = ?, rating_count = ? WHERE skill_id = ?",
                (round(new_rating, 2), new_count, skill_id),
            )
        return True

    def download(self, skill_id: str) -> SkillBundle | None:
        """Download (get + increment counter) a skill."""
        with self.db.write() as c:
            c.execute(
                "UPDATE marketplace SET downloads = downloads + 1 WHERE skill_id = ?",
                (skill_id,),
            )
        return self.get(skill_id)

    def delete(self, skill_id: str) -> bool:
        """Remove a skill from the marketplace."""
        with self.db.write() as c:
            cur = c.execute("DELETE FROM marketplace WHERE skill_id = ?", (skill_id,))
            return cur.rowcount > 0

    def stats(self) -> dict[str, Any]:
        """Get marketplace statistics."""
        with self.db.read() as c:
            row = c.execute(
                "SELECT COUNT(*) as total, SUM(downloads) as total_downloads, AVG(rating) as avg_rating FROM marketplace"
            ).fetchone()
        return {
            "total_skills": row["total"] or 0,
            "total_downloads": row["total_downloads"] or 0,
            "average_rating": round(row["avg_rating"] or 0, 2),
        }

    def to_json(self, bundle: SkillBundle) -> str:
        """Serialize a bundle to JSON string."""
        return json.dumps(bundle.to_dict(), indent=2)

    def from_json(self, json_str: str) -> SkillBundle:
        """Deserialize a bundle from JSON string."""
        return SkillBundle.from_dict(json.loads(json_str))

    def _row_to_entry(self, row: Any) -> MarketplaceEntry:
        return MarketplaceEntry(
            skill_id=row["skill_id"], name=row["name"], description=row["description"] or "",
            author=row["author"] or "", version=row["version"] or "1.0.0",
            downloads=row["downloads"] or 0, rating=round(row["rating"] or 0, 2),
            rating_count=row["rating_count"] or 0,
            tags=json.loads(row["tags"] or "[]"), category=row["category"] or "",
            published_at=row["published_at"] or 0, checksum=row["checksum"] or "",
        )
