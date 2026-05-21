"""Tests for razor init quick-start templates."""

from __future__ import annotations

from click.testing import CliRunner

from razor.cli import main


def test_init_list_templates():
    """razor init --list-templates prints available templates."""
    runner = CliRunner()
    result = runner.invoke(main, ["init", "--list-templates"])
    assert result.exit_code == 0
    # Should list all template names
    assert "blank" in result.output
    assert "web-scraper" in result.output
    assert "code-reviewer" in result.output
    assert "data-analysis" in result.output
    assert "content-gen" in result.output


def test_init_project_blank(tmp_path):
    """razor init PROJECT --template=blank creates project from blank template."""
    runner = CliRunner()
    project_dir = tmp_path / "my-project"
    result = runner.invoke(main, ["init", str(project_dir), "--template", "blank"])
    assert result.exit_code == 0
    assert "Project initialized" in result.output
    assert project_dir.exists()
    assert (project_dir / ".razorrc.yaml").exists()
    assert (project_dir / "providers.env").exists()
    assert (project_dir / "README.md").exists()
    assert (project_dir / "tasks" / "example.md").exists()


def test_init_project_web_scraper(tmp_path):
    """razor init PROJECT --template=web-scraper creates web scraper project."""
    runner = CliRunner()
    project_dir = tmp_path / "scraper-project"
    result = runner.invoke(main, ["init", str(project_dir), "--template", "web-scraper"])
    assert result.exit_code == 0
    assert project_dir.exists()
    assert (project_dir / ".razorrc.yaml").exists()
    assert (project_dir / "README.md").exists()
    # Check config has agentic mode
    content = (project_dir / ".razorrc.yaml").read_text()
    assert "agentic" in content


def test_init_project_refuses_overwrite(tmp_path):
    """razor init PROJECT refuses to overwrite existing directory."""
    runner = CliRunner()
    project_dir = tmp_path / "existing"
    project_dir.mkdir()
    result = runner.invoke(main, ["init", str(project_dir), "--template", "blank"])
    assert result.exit_code != 0
    assert "already exists" in result.output


def test_init_project_invalid_template(tmp_path):
    """razor init PROJECT --template=invalid rejects invalid template name."""
    runner = CliRunner()
    project_dir = tmp_path / "test-project"
    result = runner.invoke(main, ["init", str(project_dir), "--template", "invalid"])
    # Click should reject invalid choice
    assert result.exit_code != 0


def test_init_legacy_config_path(tmp_path, monkeypatch):
    """razor init (no project) creates config file at default path."""
    monkeypatch.setenv("HOME", str(tmp_path))
    runner = CliRunner()
    result = runner.invoke(main, ["init"])
    assert result.exit_code == 0
    assert "Config initialized" in result.output


def test_init_project_default_template(tmp_path):
    """razor init PROJECT uses blank template by default."""
    runner = CliRunner()
    project_dir = tmp_path / "default-project"
    result = runner.invoke(main, ["init", str(project_dir)])
    assert result.exit_code == 0
    assert project_dir.exists()
    assert (project_dir / ".razorrc.yaml").exists()
