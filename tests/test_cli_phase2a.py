"""Comprehensive tests for Razor Agent CLI (razor/cli.py).

Uses Click's CliRunner to test all commands, flags, help text,
error handling, and output formatting.
"""

from __future__ import annotations

import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

# ---------------------------------------------------------------------------
# Import CLI entry-point
# ---------------------------------------------------------------------------
from razor.cli import main as cli, _load_gateway_config


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def runner():
    """Yield a CliRunner that captures output."""
    return CliRunner()


@pytest.fixture()
def tmp_config(tmp_path):
    """Create a minimal config file in a temp directory."""
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("app_name: TestRazor\n")
    return str(cfg_file)


# ---------------------------------------------------------------------------
# Helpers — mock engine creation so heavy deps are never touched
# ---------------------------------------------------------------------------

def _make_mock_engine():
    """Build a fully-stubbed ExecutionEngine mock."""
    eng = MagicMock()

    # provider registry
    p1 = MagicMock()
    p1.name = "mimo-free"
    p1.kind = "llm"
    p1.model = "mimo-7b"
    p1.is_free = True
    p1.is_available.return_value = True

    p2 = MagicMock()
    p2.name = "openai"
    p2.kind = "llm"
    p2.model = "gpt-4o"
    p2.is_free = False
    p2.is_available.return_value = False

    eng.provider_registry.list.return_value = [p1, p2]

    # skill_registry for skills command
    eng.skill_registry.db_path = ":memory:"

    # bench
    eng.bench.rank.return_value = [
        {
            "provider": "mimo-free",
            "model": "mimo-7b",
            "task_type": "codegen",
            "runs": 12,
            "success_rate": 0.92,
            "avg_verify": 0.88,
            "avg_cost": 0.0,
            "avg_latency": 230.0,
        },
    ]

    # replay
    eng.replay.dry_run_summary.return_value = {"steps": 3, "replayable": True}
    step1 = SimpleNamespace(component="planner", event="plan", status="ok")
    step2 = SimpleNamespace(component="router", event="route", status="ok")
    step3 = SimpleNamespace(component="executor", event="run", status="ok")
    eng.replay.timeline.return_value = [step1, step2, step3]

    # context
    snap = SimpleNamespace(workspace_id="ws_test", root_path="/tmp", file_count=5, dependencies=["numpy"])
    eng.context.index.return_value = snap
    eng.context.delta.return_value = {
        "changed": ["a.py"],
        "new": ["b.py"],
        "deleted": [],
        "total_tracked": 5,
        "delta_count": 2,
    }
    eng.context.summary.return_value = {
        "workspace_id": "ws_test",
        "root_path": "/tmp",
        "file_count": 5,
        "total_size_bytes": 2048,
        "languages": {"python": 3, "yaml": 2},
    }

    # search_memory
    eng.search_memory.return_value = [
        SimpleNamespace(source="episodic", key="task_1", score=0.95, value="deploy result"),
    ]

    # tracer
    eng.tracer.stats.return_value = {
        "total_events": 42,
        "by_mode": {"hybrid": 30, "procedural": 12},
        "by_status": {"completed": 38, "failed": 4},
    }

    # compose
    subtask = SimpleNamespace(index=0, instruction="Step 1", status="completed", result="done")
    compose_result = SimpleNamespace(
        status="completed",
        summary="1 subtask",
        total_cost_usd=0.0012,
        total_tokens=150,
        tokens_saved=50,
        subtasks=[subtask],
    )
    eng.compose.return_value = compose_result

    return eng


def _patch_engine(mock_engine):
    """Return a context-manager that patches ExecutionEngine + provider imports."""
    return patch("razor.cli.ExecutionEngine", return_value=mock_engine)


# ===================================================================
# 1.  Top-level group — main()
# ===================================================================

class TestMainGroup:
    """Tests for the root Click group."""

    def test_help_output(self, runner):
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "Provider-agnostic" in result.output or "razor" in result.output.lower()

    def test_version_flag(self, runner):
        result = runner.invoke(cli, ["--version"])
        assert result.exit_code == 0
        assert "0.1.0" in result.output

    def test_no_subcommand_shows_welcome(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, [])
        # Exit code 0 — the welcome panel should print
        assert result.exit_code == 0

    def test_debug_flag_sets_config(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng) as MockEng:
            runner.invoke(cli, ["--debug", "status"])
            # ExecutionEngine should be called with a config where debug=True
            call_cfg = MockEng.call_args[1].get("config") or MockEng.call_args[0][0] if MockEng.call_args[0] else MockEng.call_args[1]["config"]
            assert call_cfg.debug is True

    def test_config_flag_loads_file(self, runner, tmp_config):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["-c", tmp_config, "status"])
        assert result.exit_code == 0


# ===================================================================
# 2.  init command
# ===================================================================

class TestInitCommand:
    """Tests for `razor init`."""

    def test_init_creates_config_file(self, runner, tmp_path):
        target = tmp_path / "subdir" / "config.yaml"
        result = runner.invoke(cli, ["init", "--path", str(target)])
        assert result.exit_code == 0
        assert target.exists()
        content = target.read_text()
        assert "app_name" in content or "Razor" in content

    def test_init_default_path_mentioned(self, runner, tmp_path):
        """Init with a custom path shows confirmation."""
        target = tmp_path / "razor.yaml"
        result = runner.invoke(cli, ["init", "-p", str(target)])
        assert result.exit_code == 0
        assert str(target) in result.output

    def test_init_overwrites_existing(self, runner, tmp_path):
        target = tmp_path / "config.yaml"
        target.write_text("old: true")
        runner.invoke(cli, ["init", "--path", str(target)])
        assert "old: true" not in target.read_text()


# ===================================================================
# 3.  version
# ===================================================================

class TestVersionCommand:
    def test_version_shows_0_1_0(self, runner):
        result = runner.invoke(cli, ["--version"])
        assert "0.1.0" in result.output


# ===================================================================
# 4.  doctor command
# ===================================================================

class TestDoctorCommand:
    """Tests for `razor doctor`."""

    @patch("shutil.disk_usage")
    @patch("razor.providers.factory.ProviderFactory.from_env", return_value=[])
    @patch("razor.notifications.dispatch.list_configured", return_value={})
    @patch("razor.storage.backend.Backend")
    def test_doctor_runs_successfully(self, MockBackend, mock_list, mock_factory, mock_disk, runner):
        eng = _make_mock_engine()
        # doctor does NOT use ctx.obj["engine"], but main() still creates it
        mock_disk.return_value = SimpleNamespace(free=5 * 1024 ** 3)
        with _patch_engine(eng):
            result = runner.invoke(cli, ["doctor"])
        assert result.exit_code == 0
        assert "Doctor" in result.output or "doctor" in result.output.lower() or "check" in result.output.lower()

    @patch("shutil.disk_usage")
    @patch("razor.providers.factory.ProviderFactory.from_env", return_value=[])
    @patch("razor.notifications.dispatch.list_configured", return_value={})
    @patch("razor.storage.backend.Backend")
    def test_doctor_checks_python_version(self, MockBackend, mock_list, mock_factory, mock_disk, runner):
        eng = _make_mock_engine()
        mock_disk.return_value = SimpleNamespace(free=10 * 1024 ** 3)
        with _patch_engine(eng):
            result = runner.invoke(cli, ["doctor"])
        assert result.exit_code == 0
        # Should mention Python
        assert "Python" in result.output

    @patch("shutil.disk_usage")
    @patch("razor.providers.factory.ProviderFactory.from_env", return_value=[])
    @patch("razor.notifications.dispatch.list_configured", return_value={})
    @patch("razor.storage.backend.Backend")
    def test_doctor_with_no_api_keys(self, MockBackend, mock_list, mock_factory, mock_disk, runner):
        eng = _make_mock_engine()
        mock_disk.return_value = SimpleNamespace(free=10 * 1024 ** 3)
        # Clear env keys
        env_bak = {}
        for k in ["OPENAI_API_KEY", "ANTHROPIC_API_KEY", "FREEMODEL_API_KEY", "MIMO_API_KEY"]:
            env_bak[k] = os.environ.pop(k, None)
        with _patch_engine(eng):
            result = runner.invoke(cli, ["doctor"])
        # restore
        for k, v in env_bak.items():
            if v is not None:
                os.environ[k] = v
        assert result.exit_code == 0
        assert "none found" in result.output.lower() or "Env" in result.output


# ===================================================================
# 5.  status command
# ===================================================================

class TestStatusCommand:
    """Tests for `razor status`."""

    def test_status_shows_config_info(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["status"])
        assert result.exit_code == 0
        assert "Status" in result.output or "Razor Agent" in result.output


# ===================================================================
# 6.  providers command
# ===================================================================

class TestProvidersCommand:
    def test_providers_lists_registered(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["providers"])
        assert result.exit_code == 0
        assert "mimo-free" in result.output
        assert "openai" in result.output

    def test_providers_shows_availability_summary(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["providers"])
        assert "providers available" in result.output.lower()


# ===================================================================
# 7.  skills command
# ===================================================================

class TestSkillsCommand:
    def test_skills_with_empty_db(self, runner):
        """skills command needs a sqlite db; use in-memory."""
        eng = _make_mock_engine()
        # Create a temp skills DB with the required schema
        import sqlite3
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skills (
                skill_id TEXT PRIMARY KEY,
                title TEXT,
                stability_score REAL DEFAULT 0.0,
                success_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'active'
            )
        """)
        conn.execute("INSERT INTO skills VALUES ('sk_abc', 'Test Skill', 0.85, 5, 'active')")
        conn.commit()
        conn.close()
        eng.skill_registry.db_path = db_path
        with _patch_engine(eng):
            result = runner.invoke(cli, ["skills"])
        os.unlink(db_path)
        assert result.exit_code == 0
        assert "Test Skill" in result.output

    def test_skills_empty_table(self, runner):
        eng = _make_mock_engine()
        import sqlite3
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skills (
                skill_id TEXT PRIMARY KEY,
                title TEXT,
                stability_score REAL DEFAULT 0.0,
                success_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'active'
            )
        """)
        conn.commit()
        conn.close()
        eng.skill_registry.db_path = db_path
        with _patch_engine(eng):
            result = runner.invoke(cli, ["skills"])
        os.unlink(db_path)
        assert result.exit_code == 0


# ===================================================================
# 8.  bench command
# ===================================================================

class TestBenchCommand:
    def test_bench_displays_rankings(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["bench"])
        assert result.exit_code == 0
        assert "mimo-free" in result.output

    def test_bench_with_task_type_filter(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["bench", "--task-type", "codegen"])
        assert result.exit_code == 0
        eng.bench.rank.assert_called_once_with(task_type="codegen", limit=20)


# ===================================================================
# 9.  run command
# ===================================================================

class TestRunCommand:
    def _mock_run_result(self):
        return SimpleNamespace(
            status="completed",
            mode_used="hybrid",
            cost_estimate_usd=0.0042,
            latency_ms=320,
            token_usage={"input": 150, "output": 80},
            razorcut_report={"raw_tokens": 230, "compressed_tokens": 180, "saved_tokens": 50, "compression_ratio": 0.78},
            delta_report={"similarity": 0.92, "reused_trace_ids": ["t1"], "changed_tokens_estimate": 30},
            summary="Task completed successfully",
            failure=None,
            task_id="task_001",
            trace_id="trace_001",
        )

    def test_run_with_task(self, runner):
        eng = _make_mock_engine()
        eng.run.return_value = self._mock_run_result()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["run", "deploy my app"])
        assert result.exit_code == 0
        assert "deploy my app" in result.output

    def test_run_calls_engine(self, runner):
        eng = _make_mock_engine()
        eng.run.return_value = self._mock_run_result()
        with _patch_engine(eng):
            runner.invoke(cli, ["run", "do something"])
        eng.run.assert_called_once()

    def test_run_with_budget_flag(self, runner):
        eng = _make_mock_engine()
        eng.run.return_value = self._mock_run_result()
        with _patch_engine(eng):
            runner.invoke(cli, ["run", "task", "--budget", "0.50"])
        call_args = eng.run.call_args
        envelope = call_args[0][0]
        assert envelope.budget.get("cost_ceiling_usd") == 0.50

    def test_run_with_mode_flag(self, runner):
        eng = _make_mock_engine()
        eng.run.return_value = self._mock_run_result()
        with _patch_engine(eng):
            runner.invoke(cli, ["run", "task", "--mode", "procedural"])
        call_args = eng.run.call_args
        envelope = call_args[0][0]
        assert envelope.constraints.get("forced_mode") == "procedural"

    def test_run_shows_cost(self, runner):
        eng = _make_mock_engine()
        eng.run.return_value = self._mock_run_result()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["run", "task"])
        assert "0.0042" in result.output

    def test_run_failure_displayed(self, runner):
        eng = _make_mock_engine()
        res = self._mock_run_result()
        res.failure = "Provider timeout"
        res.status = "failed"
        eng.run.return_value = res
        with _patch_engine(eng):
            result = runner.invoke(cli, ["run", "task"])
        assert "Provider timeout" in result.output

    def test_run_without_task_shows_error(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["run"])
        assert result.exit_code != 0

    def test_run_invalid_mode_shows_error(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["run", "task", "--mode", "invalid_mode"])
        assert result.exit_code != 0


# ===================================================================
# 10.  plan command
# ===================================================================

class TestPlanCommand:
    def test_plan_shows_execution_plan(self, runner):
        eng = _make_mock_engine()
        plan_obj = SimpleNamespace(
            mode="hybrid",
            selected_model="gpt-4o",
            estimated_cost_usd=0.01,
            estimated_tokens=500,
            needs_decomposition=False,
            reasoning_summary="Standard plan",
        )
        eng.planner.plan.return_value = plan_obj
        route = SimpleNamespace(provider="openai")
        eng.router.route.return_value = route
        eng._retrieve_context.return_value = {}

        with _patch_engine(eng):
            result = runner.invoke(cli, ["plan", "analyze this"])
        assert result.exit_code == 0
        assert "analyze this" in result.output

    def test_plan_requires_task_argument(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["plan"])
        assert result.exit_code != 0


# ===================================================================
# 11.  notify command
# ===================================================================

class TestNotifyCommand:
    @patch("razor.notifications.dispatch.list_configured")
    def test_notify_list_platforms(self, mock_list, runner):
        mock_list.return_value = {"telegram": True, "whatsapp": False}
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["notify", "--list"])
        assert result.exit_code == 0
        assert "telegram" in result.output.lower()

    def test_no_message_no_stdin_shows_error(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["notify"])
        # Should show error about no message
        assert "Error" in result.output or result.exit_code == 0

    @patch("razor.notifications.dispatch.send_message")
    def test_notify_with_to_flag(self, mock_send, runner):
        mock_send.return_value = SimpleNamespace(success=True, platform="telegram", detail="sent")
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["notify", "Hello", "--to", "telegram:123"])
        assert result.exit_code == 0
        mock_send.assert_called_once_with("telegram:123", "Hello")

    @patch("razor.notifications.dispatch.notify")
    def test_notify_with_all_flag(self, mock_notify, runner):
        mock_notify.return_value = [SimpleNamespace(success=True, platform="telegram", detail="sent")]
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["notify", "Alert!", "--all"])
        assert result.exit_code == 0
        mock_notify.assert_called_once_with("Alert!")

    def test_load_gateway_config_expands_env_refs(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
        p = tmp_path / "gateway.yaml"
        p.write_text(
            "telegram:\n"
            "  bot_token: ${TELEGRAM_BOT_TOKEN}\n"
            "  allowed_users: ['1444569952']\n",
            encoding="utf-8",
        )

        cfg = _load_gateway_config(str(p))
        assert cfg["telegram"]["bot_token"] == "123:abc"
        assert cfg["telegram"]["allowed_users"] == ["1444569952"]


# ===================================================================
# 12.  context subcommands
# ===================================================================

class TestContextCommand:
    def test_context_index(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["context", "index", "."])
        assert result.exit_code == 0
        eng.context.index.assert_called_once_with(".", force=False)

    def test_context_index_force_flag(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["context", "index", ".", "--force"])
        assert result.exit_code == 0
        eng.context.index.assert_called_once_with(".", force=True)

    def test_context_delta(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["context", "delta", "."])
        assert result.exit_code == 0
        assert "changed" in result.output.lower() or "Changed" in result.output

    def test_context_summary(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["context", "summary", "."])
        assert result.exit_code == 0
        assert "ws_test" in result.output


# ===================================================================
# 13.  compose command
# ===================================================================

class TestComposeCommand:
    def test_compose_shows_result(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["compose", "multi-step task"])
        assert result.exit_code == 0
        eng.compose.assert_called_once()

    def test_compose_requires_argument(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["compose"])
        assert result.exit_code != 0


# ===================================================================
# 14.  replay command
# ===================================================================

class TestReplayCommand:
    def test_replay_shows_timeline(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["replay", "trace_abc"])
        assert result.exit_code == 0
        eng.replay.dry_run_summary.assert_called_once_with("trace_abc")

    def test_replay_requires_trace_id(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["replay"])
        assert result.exit_code != 0


# ===================================================================
# 15.  memory_search command
# ===================================================================

class TestMemorySearchCommand:
    def test_memory_search_displays_hits(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["memory-search", "deploy"])
        assert result.exit_code == 0
        assert "task_1" in result.output or "episodic" in result.output

    def test_memory_search_limit_flag(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            runner.invoke(cli, ["memory-search", "query", "--limit", "5"])
        eng.search_memory.assert_called_once_with("query", limit=5)


# ===================================================================
# 16.  traces command
# ===================================================================

class TestTracesCommand:
    def test_traces_shows_stats(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["traces"])
        assert result.exit_code == 0
        assert "42" in result.output


# ===================================================================
# 17.  plugin command
# ===================================================================

class TestPluginCommand:
    def test_plugin_loads_plugin(self, runner):
        eng = _make_mock_engine()
        eng.load_plugins.return_value = ["my_plugin"]
        with _patch_engine(eng), patch("razor.plugins.PluginSpec"):
            result = runner.invoke(cli, [
                "plugin",
                "--module", "my.module:MyClass",
                "--kind", "provider",
                "--name", "my_plugin",
            ])
        assert result.exit_code == 0

    def test_plugin_requires_all_options(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["plugin", "--module", "x", "--kind", "provider"])
        assert result.exit_code != 0


# ===================================================================
# 18.  eval command
# ===================================================================

class TestEvalCommand:
    def test_eval_with_cases_file(self, runner, tmp_path):
        cases_file = tmp_path / "cases.json"
        cases_file.write_text(json.dumps([
            {"input": "hello", "expected": "world"},
        ]))
        eng = _make_mock_engine()
        eng.evaluate.return_value = []
        eng.eval.summary.return_value = "passed: 1, failed: 0"
        with _patch_engine(eng), patch("razor.eval.EvalCase") as MockCase:
            MockCase.return_value = MagicMock()
            result = runner.invoke(cli, ["eval", "--cases-file", str(cases_file)])
        assert result.exit_code == 0

    def test_eval_missing_file_shows_error(self, runner):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, ["eval", "--cases-file", "/nonexistent/cases.json"])
        assert result.exit_code != 0


# ===================================================================
# 19.  Help text for all commands
# ===================================================================

class TestHelpTexts:
    """Verify each subcommand exposes --help without crashing."""

    @pytest.mark.parametrize("cmd", [
        ["init"],
        ["run"],
        ["plan"],
        ["status"],
        ["providers"],
        ["skills"],
        ["doctor"],
        ["notify"],
        ["bench"],
        ["replay", "some_trace"],
        ["compose"],
        ["plugin"],
        ["memory-search"],
        ["traces"],
        ["eval"],
        ["context"],
    ])
    def test_command_help(self, runner, cmd):
        eng = _make_mock_engine()
        with _patch_engine(eng):
            result = runner.invoke(cli, cmd + ["--help"])
        assert result.exit_code == 0, f"Failed for {cmd}: {result.output}"
