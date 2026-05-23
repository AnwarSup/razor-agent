"""Tests for Phase 3: Docker/gVisor sandbox, provider catalog."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from razor.runtime.sandbox import SubprocessRunner, DockerRunner, GVisorRunner, SandboxResult


# ---------------------------------------------------------------------------
# SubprocessRunner (existing, verify still works)
# ---------------------------------------------------------------------------

class TestSubprocessRunner:
    """SubprocessRunner basic tests."""

    def test_run_simple_command(self):
        runner = SubprocessRunner()
        result = runner.run(["echo", "hello"])
        assert result.returncode == 0
        assert "hello" in result.stdout

    def test_run_with_timeout(self):
        runner = SubprocessRunner(timeout_s=1)
        result = runner.run(["sleep", "10"])
        assert result.timed_out is True
        assert result.returncode == 124

    def test_run_with_env(self):
        runner = SubprocessRunner()
        result = runner.run(["env"], env={"RAZOR_TEST_VAR": "hello123"})
        assert "RAZOR_TEST_VAR=hello123" in result.stdout

    def test_run_nonexistent_command(self):
        runner = SubprocessRunner()
        with pytest.raises(FileNotFoundError):
            runner.run(["nonexistent_command_xyz"])


# ---------------------------------------------------------------------------
# DockerRunner
# ---------------------------------------------------------------------------

class TestDockerRunner:
    """DockerRunner tests — mocks Docker if not available."""

    def test_check_runtime_raises_without_docker(self):
        runner = DockerRunner()
        with patch("shutil.which", return_value=None):
            with pytest.raises(RuntimeError, match="docker not found"):
                runner._check_runtime()

    def test_check_runtime_returns_path(self):
        runner = DockerRunner()
        with patch("shutil.which", return_value="/usr/bin/docker"):
            assert runner._check_runtime() == "/usr/bin/docker"

    def test_run_calls_docker_with_correct_args(self):
        runner = DockerRunner(image="python:3.12-slim", max_memory_mb=256, network_disabled=True)
        with patch("shutil.which", return_value="/usr/bin/docker"):
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = MagicMock(
                    returncode=0, stdout="ok", stderr="", 
                )
                result = runner.run(["python", "-c", "print('hi')"])
                assert result.returncode == 0
                call_args = mock_run.call_args[0][0]
                assert call_args[0] == "/usr/bin/docker"
                assert "run" in call_args
                assert "--memory" in call_args
                assert "256m" in call_args
                assert "--network=none" in call_args
                assert "python:3.12-slim" in call_args

    def test_run_timeout_returns_timeout_result(self):
        import subprocess
        runner = DockerRunner(image="python:3.12-slim", timeout_s=1)
        with patch("shutil.which", return_value="/usr/bin/docker"):
            with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=1)):
                result = runner.run(["sleep", "10"])
                assert result.timed_out is True
                assert result.returncode == 124


# ---------------------------------------------------------------------------
# GVisorRunner
# ---------------------------------------------------------------------------

class TestGVisorRunner:
    """GVisorRunner tests."""

    def test_gvisor_adds_runtime_flag(self):
        runner = GVisorRunner(image="python:3.12-slim", max_memory_mb=128)
        with patch("shutil.which", return_value="/usr/bin/docker"):
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
                result = runner.run(["echo", "test"])
                call_args = mock_run.call_args[0][0]
                assert "--runtime=runsc" in call_args
                assert "128m" in call_args


# ---------------------------------------------------------------------------
# Provider Catalog
# ---------------------------------------------------------------------------

class TestProviderCatalog:
    """Provider catalog config-driven registration."""

    def test_load_from_env(self):
        from razor.providers.catalog import ProviderCatalog
        from razor.providers.registry import ProviderRegistry

        registry = ProviderRegistry()
        catalog = ProviderCatalog(registry)
        # This may return 0 if no env vars set, but should not crash
        count = catalog.load_from_env()
        assert isinstance(count, int)

    def test_list_available(self):
        from razor.providers.catalog import ProviderCatalog
        from razor.providers.registry import ProviderRegistry

        registry = ProviderRegistry()
        catalog = ProviderCatalog(registry)
        available = catalog.list_available()
        assert isinstance(available, list)

    def test_summary(self):
        from razor.providers.catalog import ProviderCatalog
        from razor.providers.registry import ProviderRegistry

        registry = ProviderRegistry()
        catalog = ProviderCatalog(registry)
        summary = catalog.summary()
        assert "total" in summary
        assert "available" in summary
        assert "free" in summary

    def test_load_from_file_nonexistent(self, tmp_path):
        from razor.providers.catalog import ProviderCatalog
        from razor.providers.registry import ProviderRegistry

        registry = ProviderRegistry()
        catalog = ProviderCatalog(registry)
        count = catalog.load_from_file(tmp_path / "nonexistent.yaml")
        assert count == 0

    def test_load_from_file_yaml(self, tmp_path):
        import yaml
        from razor.providers.catalog import ProviderCatalog
        from razor.providers.registry import ProviderRegistry

        config_file = tmp_path / "providers.yaml"
        config_file.write_text(yaml.dump({
            "providers": [
                {"name": "test-mimo", "kind": "mimo", "api_key": "test-key", "is_free": True},
            ]
        }))

        registry = ProviderRegistry()
        catalog = ProviderCatalog(registry)
        count = catalog.load_from_file(config_file)
        assert count >= 1
        providers = registry.list()
        names = [p.name for p in providers]
        assert any("mimo" in n for n in names)
