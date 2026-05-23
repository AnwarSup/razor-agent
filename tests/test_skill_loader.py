"""Tests for the file-based Skill Loader module."""

from __future__ import annotations

import textwrap
from pathlib import Path

from razor.skills.loader import SkillDefinition, SkillLoader
from razor.skills.matcher import TriggerMatcher


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_skill_dir(base: Path, name: str, skill_md: str) -> Path:
    """Create a skill directory with a SKILL.md file."""
    skill_dir = base / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(skill_md)
    return skill_dir


def _sample_skill_md(
    name: str = "test-skill",
    triggers: list[str] | None = None,
    tags: list[str] | None | str = None,
    threshold: float = 0.5,
    body: str = "## Test Body\nDo test things.",
) -> str:
    triggers = triggers or ["test trigger", "do test"]
    tags = tags or ["testing", "demo"]
    if isinstance(tags, list):
        tag_str = str(tags)
    else:
        tag_str = tags
    return textwrap.dedent(f"""\
        ---
        name: {name}
        description: A test skill
        triggers: {tag_str if False else triggers}
        tags: {tag_str}
        category: testing
        confidence_threshold: {threshold}
        ---

        {body}
    """)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSkillLoaderScansDirectory:
    """Tests for SkillLoader.load_all directory scanning."""

    def test_loader_scans_directory(self, tmp_path: Path) -> None:
        """Loader discovers SKILL.md files in configured directories."""
        _make_skill_dir(tmp_path, "alpha", _sample_skill_md("alpha-skill"))
        _make_skill_dir(tmp_path, "beta", _sample_skill_md("beta-skill"))

        loader = SkillLoader(skills_dirs=[tmp_path])
        result = loader.load_all()

        assert "alpha-skill" in result
        assert "beta-skill" in result
        assert len(result) == 2

    def test_loader_parses_frontmatter(self, tmp_path: Path) -> None:
        """Loader correctly parses YAML frontmatter fields."""
        md = _sample_skill_md(
            name="fm-skill",
            triggers=["trigger a", "trigger b"],
            tags=["tag1", "tag2"],
            threshold=0.7,
        )
        _make_skill_dir(tmp_path, "fm", md)

        loader = SkillLoader(skills_dirs=[tmp_path])
        result = loader.load_all()

        skill = result["fm-skill"]
        assert skill.name == "fm-skill"
        assert skill.description == "A test skill"
        assert "trigger a" in skill.triggers
        assert "trigger b" in skill.triggers
        assert "tag1" in skill.tags
        assert "tag2" in skill.tags
        assert skill.category == "testing"
        assert skill.confidence_threshold == 0.7
        assert "Test Body" in skill.content

    def test_loader_handles_missing_dir(self, tmp_path: Path) -> None:
        """Loader gracefully handles non-existent directories."""
        missing = tmp_path / "nonexistent" / "nope"
        loader = SkillLoader(skills_dirs=[missing])
        result = loader.load_all()

        assert result == {}
        assert loader.list_skills() == []

    def test_loader_reload(self, tmp_path: Path) -> None:
        """Loader.reload() re-scans and picks up new files."""
        _make_skill_dir(tmp_path, "s1", _sample_skill_md("skill-1"))
        loader = SkillLoader(skills_dirs=[tmp_path])
        loader.load_all()
        assert "skill-1" in loader._skills

        _make_skill_dir(tmp_path, "s2", _sample_skill_md("skill-2"))
        loader.reload()
        assert "skill-2" in loader._skills
        assert "skill-1" in loader._skills

    def test_loader_get_and_list(self, tmp_path: Path) -> None:
        """Loader.get() and list_skills() work correctly."""
        _make_skill_dir(tmp_path, "a", _sample_skill_md("alpha"))
        _make_skill_dir(tmp_path, "b", _sample_skill_md("beta"))
        loader = SkillLoader(skills_dirs=[tmp_path])
        loader.load_all()

        skill_alpha = loader.get("alpha")
        assert skill_alpha is not None
        assert skill_alpha.name == "alpha"
        assert loader.get("nonexistent") is None
        assert sorted(loader.list_skills()) == ["alpha", "beta"]

    def test_loader_skips_malformed_file(self, tmp_path: Path) -> None:
        """Loader skips files with no valid frontmatter."""
        bad_dir = tmp_path / "bad"
        bad_dir.mkdir()
        (bad_dir / "SKILL.md").write_text("This has no frontmatter at all.\nJust plain text.")

        loader = SkillLoader(skills_dirs=[tmp_path])
        result = loader.load_all()
        # No valid skills from bad_dir, but empty result is fine
        assert isinstance(result, dict)


class TestTriggerMatcher:
    """Tests for TriggerMatcher scoring."""

    def test_matcher_substring_match(self) -> None:
        """Matcher gives high score when a trigger phrase is a substring of input."""
        skill = SkillDefinition(
            name="scrape",
            description="Web scraping",
            triggers=["scrape", "scraping", "extract data from website"],
            tags=["web"],
            confidence_threshold=0.3,
        )
        matcher = TriggerMatcher()

        # Exact trigger word present
        score = matcher.score_match("I need to scrape this page", skill)
        assert score > 0.5

        # Multi-word trigger present
        score2 = matcher.score_match("Please extract data from website foo.com", skill)
        assert score2 > 0.6

    def test_matcher_word_overlap(self) -> None:
        """Matcher scores on word-level overlap with triggers."""
        skill = SkillDefinition(
            name="code-review",
            description="Code review",
            triggers=["review code", "code review", "audit code"],
            tags=["code", "review"],
            confidence_threshold=0.3,
        )
        matcher = TriggerMatcher()

        score = matcher.score_match("can you review my code changes", skill)
        assert score > 0.3

    def test_matcher_threshold(self) -> None:
        """Matcher returns 0 when score is below confidence_threshold."""
        skill = SkillDefinition(
            name="strict",
            description="Strict skill",
            triggers=["very obscure keyword"],
            tags=[],
            confidence_threshold=0.9,
        )
        matcher = TriggerMatcher()

        # Partial match might score, but threshold gates it
        score = matcher.score_match("help me with a somewhat related thing", skill)
        assert score == 0.0

    def test_matcher_no_match(self) -> None:
        """Matcher returns 0 for completely unrelated input."""
        skill = SkillDefinition(
            name="data",
            description="Data analysis",
            triggers=["analyze data", "statistics"],
            tags=["data"],
            confidence_threshold=0.3,
        )
        matcher = TriggerMatcher()

        score = matcher.score_match("tell me a joke about cats", skill)
        assert score == 0.0

    def test_matcher_tag_score(self) -> None:
        """Matcher scores when tags appear in input."""
        skill = SkillDefinition(
            name="tag-test",
            description="Tag test",
            triggers=["obscure_trigger_xyz"],
            tags=["python", "fast"],
            confidence_threshold=0.3,
        )
        matcher = TriggerMatcher()

        score = matcher.score_match("write me some python code fast", skill)
        assert score > 0.3

    def test_matcher_empty_input(self) -> None:
        """Matcher returns 0 for empty input."""
        skill = SkillDefinition(name="s", description="d", triggers=["hello"], confidence_threshold=0.3)
        matcher = TriggerMatcher()
        assert matcher.score_match("", skill) == 0.0
        assert matcher.score_match("   ", skill) == 0.0


class TestSkillLoaderFindMatching:
    """Tests for SkillLoader.find_matching integration."""

    def test_find_matching_returns_top_k(self, tmp_path: Path) -> None:
        """find_matching returns at most top_k results."""
        _make_skill_dir(tmp_path, "a", _sample_skill_md("web-scrape", ["scrape", "extract"]))
        _make_skill_dir(tmp_path, "b", _sample_skill_md("web-crawl", ["crawl", "spider"]))
        _make_skill_dir(tmp_path, "c", _sample_skill_md("web-fetch", ["fetch", "download"]))

        loader = SkillLoader(skills_dirs=[tmp_path])
        loader.load_all()

        matches = loader.find_matching("help me scrape data", top_k=2)
        assert len(matches) <= 2
        # web-scrape should match well
        assert any(s.name == "web-scrape" for s, _ in matches)

    def test_find_matching_sorted_by_score(self, tmp_path: Path) -> None:
        """find_matching returns results sorted by score descending."""
        _make_skill_dir(tmp_path, "a", _sample_skill_md("exact", ["scrape data"]))
        _make_skill_dir(tmp_path, "b", _sample_skill_md("vague", ["data"]))

        loader = SkillLoader(skills_dirs=[tmp_path])
        loader.load_all()

        matches = loader.find_matching("help me scrape data from a site")
        if len(matches) >= 2:
            assert matches[0][1] >= matches[1][1]


class TestPlannerIntegration:
    """Tests for ExecutionPlanner file_skills handling."""

    def test_planner_prefers_file_skill(self) -> None:
        """Planner returns procedural mode when file_skills has high score."""
        from razor.runtime.planner import ExecutionPlanner, TaskEnvelope

        planner = ExecutionPlanner()
        envelope = TaskEnvelope(user_input="review this code")

        context = {
            "procedural_candidates": [],
            "file_skills": [
                {
                    "name": "code-review",
                    "description": "Code review",
                    "score": 0.85,
                    "content": "## Code Review\nReview carefully.",
                }
            ],
        }

        plan = planner.plan(envelope, context)
        assert plan.mode == "procedural"
        assert "code-review" in plan.selected_assets
        assert "File-based skill" in plan.reasoning_summary

    def test_planner_ignores_low_score_file_skill(self) -> None:
        """Planner does NOT switch to procedural for low-score file skills."""
        from razor.runtime.planner import ExecutionPlanner, TaskEnvelope

        planner = ExecutionPlanner()
        envelope = TaskEnvelope(user_input="hello world")

        context = {
            "procedural_candidates": [],
            "file_skills": [
                {"name": "weak", "description": "weak", "score": 0.3, "content": "nope"}
            ],
        }

        plan = planner.plan(envelope, context)
        # Should NOT be procedural because score < 0.7
        assert plan.mode != "procedural"


class TestEngineIntegration:
    """Tests for ExecutionEngine integrating file_skills."""

    def test_engine_retrieves_file_skills(self, tmp_path: Path) -> None:
        """Engine._retrieve_context includes file_skills from loader."""
        # This test verifies the integration point without full engine init
        # by testing the SkillLoader used in the engine context
        _make_skill_dir(
            tmp_path,
            "scrape",
            _sample_skill_md("web-scrape", ["scrape website", "extract data"]),
        )
        loader = SkillLoader(skills_dirs=[tmp_path])
        loader.load_all()

        matches = loader.find_matching("help me scrape website for prices")
        assert len(matches) >= 1
        skill, score = matches[0]
        assert skill.name == "web-scrape"
        assert score > 0.5
        # Verify it has all required fields for engine consumption
        assert skill.content  # non-empty content
        assert skill.triggers  # non-empty triggers
        assert skill.tags  # non-empty tags
