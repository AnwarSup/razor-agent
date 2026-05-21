"""Tests for RazorCompose and RazorContext."""

import os
import tempfile
from pathlib import Path

from razor.memory.context import RazorContext
from razor.runtime.compose import TaskDecomposer, RazorCompose
from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope
from razor.providers.llm.mimo import MiMoProvider


# --- RazorCompose tests ---

def test_task_decomposer_simple():
    d = TaskDecomposer()
    assert d.should_decompose("audit codebase then fix bugs and deploy") is True


def test_task_decomposer_single():
    d = TaskDecomposer()
    assert d.should_decompose("summarize this log") is False


def test_task_decomposer_splits_correctly():
    d = TaskDecomposer()
    tasks = d.decompose("audit codebase, fix bugs, write tests")
    assert len(tasks) >= 2


def test_compose_runs_subtasks():
    engine = ExecutionEngine()
    engine.register_provider(MiMoProvider(is_free=True))
    envelope = TaskEnvelope(user_input="summarize logs, fix errors, check output")
    result = engine.compose(envelope)
    assert result.status in ("completed", "partial", "failed")
    assert len(result.subtasks) >= 2
    assert result.total_tokens >= 0


# --- RazorContext tests ---

def test_context_index(tmp_path):
    ctx = RazorContext(db_path=str(tmp_path / "ctx.db"))
    (tmp_path / "main.py").write_text("print('hello')")
    (tmp_path / "README.md").write_text("# Project")
    snap = ctx.index(str(tmp_path))
    assert snap.file_count >= 2
    assert snap.workspace_id


def test_context_delta_detects_new_file(tmp_path):
    ctx = RazorContext(db_path=str(tmp_path / "ctx.db"))
    (tmp_path / "main.py").write_text("print('hello')")
    ctx.index(str(tmp_path))
    (tmp_path / "new_module.py").write_text("def foo(): pass")
    delta = ctx.delta(str(tmp_path))
    assert "new_module.py" in delta["new"]


def test_context_notes(tmp_path):
    ctx = RazorContext(db_path=str(tmp_path / "ctx.db"))
    ctx.set_note(str(tmp_path), "team", "backend")
    assert ctx.get_note(str(tmp_path), "team") == "backend"


def test_context_summary(tmp_path):
    ctx = RazorContext(db_path=str(tmp_path / "ctx.db"))
    (tmp_path / "a.py").write_text("x = 1")
    (tmp_path / "b.py").write_text("y = 2")
    ctx.index(str(tmp_path))
    s = ctx.summary(str(tmp_path))
    assert s["file_count"] >= 2
    assert "py" in s["languages"]
