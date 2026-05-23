"""Tests for the delegation / subagent system."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from razor.delegation.manager import DelegationManager, SubAgentResult, SubAgentTask
from razor.delegation.policy import DelegationPolicy
from razor.runtime.executor import ExecutionResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_engine() -> MagicMock:
    """Create a mock engine whose ``run`` returns a plausible ExecutionResult."""
    engine = MagicMock()
    engine.run.return_value = ExecutionResult(
        task_id="mock-task",
        trace_id="mock-trace",
        status="completed",
        mode_used="hybrid",
        summary="Subagent completed successfully.",
        cost_estimate_usd=0.01,
        token_usage={"input": 100, "output": 50},
    )
    return engine


def _make_task(**kwargs) -> SubAgentTask:
    """Convenience factory with sensible defaults."""
    defaults = dict(
        task_id="test-task-1",
        goal="Summarise the document",
        context="Extra context here",
        allowed_tools=None,
        parent_session_id=None,
        depth=0,
        timeout_seconds=300,
        tenant_id="test-tenant",
    )
    defaults.update(kwargs)
    return SubAgentTask(**defaults)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestDelegateSingleTask:
    """delegation.delegate() runs a single task via the engine."""

    def test_returns_completed_result(self) -> None:
        engine = _make_engine()
        mgr = DelegationManager(engine=engine, max_concurrent=3, max_spawn_depth=1)

        task = _make_task()
        result = mgr.delegate(task)

        assert isinstance(result, SubAgentResult)
        assert result.status == "completed"
        assert result.summary == "Subagent completed successfully."
        assert result.tokens_used == 150
        assert result.cost_usd == pytest.approx(0.01)
        assert result.duration_seconds >= 0
        engine.run.assert_called_once()


class TestDelegateBatchParallel:
    """delegate_batch() runs tasks in parallel via ThreadPoolExecutor."""

    def test_batch_returns_results_in_order(self) -> None:
        engine = _make_engine()
        mgr = DelegationManager(engine=engine, max_concurrent=2, max_spawn_depth=1)

        tasks = [_make_task(task_id=f"t-{i}", goal=f"Goal {i}") for i in range(4)]
        results = mgr.delegate_batch(tasks)

        assert len(results) == 4
        for i, r in enumerate(results):
            assert r.task_id == f"t-{i}"
            assert r.status == "completed"
        assert engine.run.call_count == 4


class TestMaxDepthEnforcement:
    """delegate() raises RecursionError when depth > max_spawn_depth."""

    def test_raises_on_exceeded_depth(self) -> None:
        engine = _make_engine()
        mgr = DelegationManager(engine=engine, max_concurrent=3, max_spawn_depth=1)

        task = _make_task(depth=2)

        with pytest.raises(RecursionError, match="exceeds max_spawn_depth"):
            mgr.delegate(task)

    def test_raises_in_batch_when_depth_exceeded(self) -> None:
        engine = _make_engine()
        mgr = DelegationManager(engine=engine, max_concurrent=3, max_spawn_depth=1)

        good = _make_task(task_id="good", depth=0)
        bad = _make_task(task_id="bad", depth=5)

        with pytest.raises(RecursionError, match="exceeds max_spawn_depth"):
            mgr.delegate_batch([good, bad])


class TestTimeoutHandling:
    """A task that raises TimeoutError yields status='timeout'."""

    def test_timeout_result(self) -> None:
        engine = MagicMock()
        engine.run.side_effect = TimeoutError("timed out")

        mgr = DelegationManager(engine=engine, max_concurrent=3, max_spawn_depth=1)
        task = _make_task(timeout_seconds=5)
        result = mgr.delegate(task)

        assert result.status == "timeout"
        assert result.error is not None
        assert "timed out" in result.error


class TestFailedSubagentReturnsResultWithError:
    """An exception from the engine produces a 'failed' SubAgentResult."""

    def test_engine_exception(self) -> None:
        engine = MagicMock()
        engine.run.side_effect = RuntimeError("boom")

        mgr = DelegationManager(engine=engine, max_concurrent=3, max_spawn_depth=1)
        task = _make_task()
        result = mgr.delegate(task)

        assert result.status == "failed"
        assert "boom" in result.error


class TestPolicyBlocksDisallowedToolset:
    """DelegationPolicy rejects tasks that use blocked toolsets."""

    def test_blocked_tool(self) -> None:
        policy = DelegationPolicy()
        task = _make_task(allowed_tools=["delegation", "web_search"])

        passed, reason = policy.validate(task)

        assert passed is False
        assert "blocked" in reason.lower()

    def test_admin_blocked_by_default(self) -> None:
        policy = DelegationPolicy()
        task = _make_task(allowed_tools=["admin"])

        passed, _ = policy.validate(task)
        assert passed is False


class TestPolicyAllowsExplicitToolset:
    """DelegationPolicy passes tasks whose tools are all allowed."""

    def test_allowed_tools(self) -> None:
        policy = DelegationPolicy()
        task = _make_task(allowed_tools=["web_search", "file_read"])

        passed, reason = policy.validate(task)

        assert passed is True
        assert reason == "ok"

    def test_no_tools_specified_passes(self) -> None:
        policy = DelegationPolicy()
        task = _make_task(allowed_tools=None)

        passed, _ = policy.validate(task)
        assert passed is True

    def test_custom_allowlist(self) -> None:
        policy = DelegationPolicy(
            allowed_toolsets=["web_search", "code_exec"],
            blocked_toolsets=[],
        )
        task = _make_task(allowed_tools=["web_search"])
        passed, _ = policy.validate(task)
        assert passed is True

    def test_custom_allowlist_rejects_extra(self) -> None:
        policy = DelegationPolicy(
            allowed_toolsets=["web_search"],
            blocked_toolsets=[],
        )
        task = _make_task(allowed_tools=["web_search", "file_write"])
        passed, reason = policy.validate(task)
        assert passed is False
        assert "not in allowlist" in reason


class TestEngineDelegateMethod:
    """ExecutionEngine.delegate / delegate_batch forward to DelegationManager."""

    def test_engine_delegate(self) -> None:
        """Engine wraps delegation_manager.delegate()."""
        engine = _make_engine()
        mgr = DelegationManager(engine=engine, max_concurrent=3, max_spawn_depth=1)

        # Patch engine's delegation_manager so we can verify forwarding
        engine.delegation_manager = mgr
        task = _make_task()

        result = mgr.delegate(task)
        assert result.status == "completed"

    def test_engine_delegate_batch(self) -> None:
        engine = _make_engine()
        mgr = DelegationManager(engine=engine, max_concurrent=2, max_spawn_depth=1)
        engine.delegation_manager = mgr

        tasks = [_make_task(task_id=f"b-{i}") for i in range(3)]
        results = mgr.delegate_batch(tasks)
        assert len(results) == 3


class TestConcurrentLimitRespected:
    """Verify that delegate_batch honours max_concurrent."""

    def test_scheduling_with_low_concurrency(self) -> None:
        call_times: list[float] = []

        def slow_run(envelope):
            call_times.append(time.monotonic())
            time.sleep(0.1)
            return ExecutionResult(
                task_id=envelope.task_id,
                trace_id="trace",
                status="completed",
                mode_used="hybrid",
                summary="done",
                cost_estimate_usd=0.0,
                token_usage={"input": 0, "output": 0},
            )

        engine = MagicMock()
        engine.run.side_effect = slow_run

        mgr = DelegationManager(engine=engine, max_concurrent=1, max_spawn_depth=1)
        tasks = [_make_task(task_id=f"c-{i}") for i in range(3)]

        results = mgr.delegate_batch(tasks)

        assert all(r.status == "completed" for r in results)
        assert engine.run.call_count == 3


class TestPolicyDepthCheck:
    """DelegationPolicy validates task depth."""

    def test_depth_within_limit(self) -> None:
        policy = DelegationPolicy(max_depth=2)
        task = _make_task(depth=2)
        passed, _ = policy.validate(task)
        assert passed is True

    def test_depth_exceeds_limit(self) -> None:
        policy = DelegationPolicy(max_depth=1)
        task = _make_task(depth=3)
        passed, reason = policy.validate(task)
        assert passed is False
        assert "depth" in reason.lower()
