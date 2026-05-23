"""Tests for engine._reflect() — crystallizer on success, heal on failure."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from razor.memory.procedural import SkillRegistry
from razor.runtime.engine import ExecutionEngine
from razor.runtime.executor import ExecutionResult


@pytest.fixture
def registry(tmp_path):
    return SkillRegistry(db_path=str(tmp_path / "skills.db"))


def _envelope(user_input="deploy app", trace_id="tr1", task_id="t1", metadata=None):
    e = SimpleNamespace(
        user_input=user_input,
        trace_id=trace_id,
        task_id=task_id,
        metadata=metadata or {"tenant_id": "system"},
    )
    return e


def _plan(mode="agentic", selected_assets=None):
    return SimpleNamespace(mode=mode, selected_assets=selected_assets or [])


def _result(status="completed", mode_used="agentic", summary="ok", verification=None):
    return ExecutionResult(
        task_id="t1",
        trace_id="tr1",
        status=status,
        summary=summary,
        mode_used=mode_used,
        provider_used="openai",
        tool_calls=[],
        verification=verification,
    )


def _make_engine(tmp_path):
    """Create an ExecutionEngine with mocked providers (no real API keys needed)."""
    with patch("razor.runtime.engine.ProviderFactory") as mock_pf:
        mock_pf.from_env.return_value = []
        mock_pf.from_config.return_value = []
        engine = ExecutionEngine()
    return engine


# --- Reflect on success → crystallizer ---


def test_reflect_calls_crystallizer_on_completed(tmp_path):
    engine = _make_engine(tmp_path)
    engine.crystallizer = MagicMock()
    engine.crystallizer.evaluate.return_value = {"action": "created", "skill_id": "s1", "status": "candidate"}

    envelope = _envelope()
    plan = _plan()
    result = _result(status="completed")

    engine._reflect(envelope, plan, result)
    engine.crystallizer.evaluate.assert_called_once()
    call_args = engine.crystallizer.evaluate.call_args[0][0]
    assert call_args["user_input"] == "deploy app"
    assert call_args["plan_mode"] == "agentic"


def test_reflect_calls_crystallizer_on_partial(tmp_path):
    engine = _make_engine(tmp_path)
    engine.crystallizer = MagicMock()

    engine._reflect(_envelope(), _plan(), _result(status="partial"))
    engine.crystallizer.evaluate.assert_called_once()


def test_reflect_skips_crystallizer_on_failed(tmp_path):
    engine = _make_engine(tmp_path)
    engine.crystallizer = MagicMock()
    engine.heal = MagicMock()

    engine._reflect(_envelope(), _plan(), _result(status="failed"))
    engine.crystallizer.evaluate.assert_not_called()


def test_reflect_blocks_crystallization_when_verification_says_so(tmp_path):
    engine = _make_engine(tmp_path)
    engine.crystallizer = MagicMock()
    engine.tracer = MagicMock()

    result = _result(
        status="completed",
        verification={"crystallization_blocked": True, "block_reason": "non_empty_output"},
    )
    engine._reflect(_envelope(), _plan(), result)
    engine.crystallizer.evaluate.assert_not_called()


# --- Reflect on procedural failure → heal ---


def test_reflect_triggers_heal_on_procedural_failure(tmp_path):
    engine = _make_engine(tmp_path)
    engine.heal = MagicMock()
    engine.skill_registry = MagicMock()
    engine.skill_registry.record_failure.return_value = {"status": "degraded"}

    plan = _plan(mode="procedural", selected_assets=["skill_deploy"])
    result = _result(status="failed", mode_used="procedural")

    engine._reflect(_envelope(), plan, result)
    engine.skill_registry.record_failure.assert_called_once_with("skill_deploy", tenant_id="system")
    engine.heal.check_and_repair.assert_called_once_with("skill_deploy", tenant_id="system")


def test_reflect_no_heal_when_not_degraded(tmp_path):
    engine = _make_engine(tmp_path)
    engine.heal = MagicMock()
    engine.skill_registry = MagicMock()
    engine.skill_registry.record_failure.return_value = {"status": "active"}  # not degraded

    plan = _plan(mode="procedural", selected_assets=["skill_deploy"])
    result = _result(status="failed", mode_used="procedural")

    engine._reflect(_envelope(), plan, result)
    engine.heal.check_and_repair.assert_not_called()


def test_reflect_procedural_failure_no_skill_id(tmp_path):
    """If procedural failure has no selected_assets, should not crash."""
    engine = _make_engine(tmp_path)
    engine.heal = MagicMock()

    plan = _plan(mode="procedural", selected_assets=[])
    result = _result(status="failed", mode_used="procedural")

    engine._reflect(_envelope(), plan, result)
    engine.heal.check_and_repair.assert_not_called()
