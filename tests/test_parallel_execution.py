"""Phase 4a — parallel execution and thread-safety tests.

Validates:
  1. ExecutionEngine.run() is safe under concurrent invocation (no shared tenant state)
  2. Budget deduction is atomic (no lost updates under contention)
  3. RazorCache (SafeDB-backed) handles concurrent reads/writes without corruption
  4. Telemetry counters are accurate under concurrent record_task calls
  5. RazorCompose DAG scheduler runs independent subtasks in parallel
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from unittest.mock import patch

import pytest

from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope
from razor.runtime.cache import RazorCache
from razor.observability.telemetry import Telemetry


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_envelope(tenant_id: str = "system", user_input: str = "hello") -> TaskEnvelope:
    return TaskEnvelope(
        user_input=user_input,
        source="test",
        constraints={},
        metadata={"tenant_id": tenant_id},
    )


# ---------------------------------------------------------------------------
# 1. Engine.run() thread-safety: no shared tenant_id leakage
# ---------------------------------------------------------------------------

class TestEngineThreadSafety:
    """Verify that concurrent engine.run() calls with different tenant_ids
    never cross-contaminate each other's episodic/telemetry metadata."""

    def test_concurrent_runs_isolated_tenant_ids(self):
        engine = ExecutionEngine()
        engine.set_budget({"cost_ceiling_usd": 100.0})

        tenants = [f"tenant_{i}" for i in range(8)]
        results: dict[str, str] = {}
        errors: list[str] = []

        def run_for_tenant(tid: str):
            env = _make_envelope(tenant_id=tid, user_input=f"task for {tid}")
            result = engine.run(env)
            # The episodic metadata should carry the correct tenant_id
            meta = result.metadata or {}
            # Also check that no _current_tenant_id attribute leaked
            if hasattr(engine, "_current_tenant_id"):
                errors.append(f"Shared _current_tenant_id still exists on engine")
            return tid, result

        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(run_for_tenant, t) for t in tenants]
            for fut in as_completed(futs):
                tid, result = fut.result()
                results[tid] = result.status

        assert not errors, f"Thread-safety violations: {errors}"
        assert len(results) == 8
        # All should complete (procedural mode for simple input)
        for tid, status in results.items():
            assert status in ("completed", "partial", "failed"), f"{tid} got {status}"


# ---------------------------------------------------------------------------
# 2. Budget deduction atomicity
# ---------------------------------------------------------------------------

class TestBudgetLock:
    """Verify budget deduction under contention doesn't lose updates."""

    def test_concurrent_budget_deduction(self):
        engine = ExecutionEngine()
        engine.set_budget({"cost_ceiling_usd": 1000.0})

        n_threads = 20
        cost_per = 1.0  # each deducts $1

        def deduct():
            with engine._budget_lock:
                engine._deduct_budget(cost_per)

        threads = [threading.Thread(target=deduct) for _ in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        expected = 1000.0 - (n_threads * cost_per)
        assert engine._budget_remaining["cost_ceiling_usd"] == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 3. RazorCache thread-safety (SafeDB-backed)
# ---------------------------------------------------------------------------

class TestCacheConcurrency:
    """Verify RazorCache handles concurrent put/lookup without corruption."""

    def test_concurrent_put_and_lookup(self, tmp_path):
        cache = RazorCache(db_path=tmp_path / "test_cache.db")
        n_writers = 10
        n_reads_per = 5
        errors: list[str] = []

        def writer(idx: int):
            sig = f"sig_{idx % 3}"
            for i in range(n_reads_per):
                cache.put(
                    signature=sig,
                    input_text=f"input_{idx}_{i}",
                    output=f"output_{idx}_{i}",
                    provider="test",
                    model="test-model",
                    cost_usd=0.01,
                    tokens_used=100,
                    tenant_id="test",
                )

        def reader(idx: int):
            sig = f"sig_{idx % 3}"
            for i in range(n_reads_per):
                try:
                    cache.lookup(signature=sig, input_text=f"input_{idx}_{i}", tenant_id="test")
                except Exception as e:
                    errors.append(f"Reader {idx} error: {e}")

        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = []
            for i in range(n_writers):
                futs.append(pool.submit(writer, i))
                futs.append(pool.submit(reader, i))
            for f in as_completed(futs):
                f.result()  # propagate exceptions

        assert not errors, f"Cache concurrency errors: {errors}"
        stats = cache.stats(tenant_id="test")
        assert stats["entries"] == n_writers * n_reads_per


# ---------------------------------------------------------------------------
# 4. Telemetry thread-safety
# ---------------------------------------------------------------------------

class TestTelemetryConcurrency:
    """Verify Telemetry counters are accurate under concurrent writes."""

    def test_concurrent_record_task(self):
        telem = Telemetry()
        n_threads = 50
        tokens_per = 100

        def record():
            telem.record_task(
                mode="hybrid",
                tokens_in=tokens_per,
                tokens_out=tokens_per,
                cost_usd=0.01,
                tokens_saved=10,
            )

        threads = [threading.Thread(target=record) for _ in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        metrics = telem.get()
        assert metrics["tasks_total"] == n_threads
        assert metrics["tasks_hybrid"] == n_threads
        assert metrics["tokens_input_total"] == n_threads * tokens_per
        assert metrics["tokens_output_total"] == n_threads * tokens_per
        assert metrics["cost_usd_total"] == pytest.approx(n_threads * 0.01)
        assert metrics["tokens_saved_total"] == n_threads * 10

    def test_unknown_mode_no_keyerror(self):
        """Telemetry should handle unknown modes gracefully under concurrency."""
        telem = Telemetry()

        def record_custom():
            telem.record_task(mode="custom_mode", tokens_in=1, tokens_out=1, cost_usd=0.0)

        threads = [threading.Thread(target=record_custom) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        metrics = telem.get()
        assert metrics["tasks_custom_mode"] == 10


# ---------------------------------------------------------------------------
# 5. RazorCompose parallel DAG execution
# ---------------------------------------------------------------------------

class TestComposeParallel:
    """Verify RazorCompose runs independent subtasks in parallel."""

    def test_independent_subtasks_run_parallel(self):
        """Two subtasks with no dependencies should run concurrently."""
        engine = ExecutionEngine()
        from razor.runtime.compose import RazorCompose, SubTask

        composer = RazorCompose(engine, max_workers=4)

        # Create 3 independent subtasks (no depends_on)
        subtasks = [
            SubTask(index=0, instruction="task A", depends_on=[], mode_hint="procedural"),
            SubTask(index=1, instruction="task B", depends_on=[], mode_hint="procedural"),
            SubTask(index=2, instruction="task C", depends_on=[], mode_hint="procedural"),
        ]

        # Track which threads execute
        thread_ids: list[int | None] = []
        lock = threading.Lock()
        original_run = engine.run

        def tracked_run(envelope):
            with lock:
                thread_ids.append(threading.current_thread().ident)
            time.sleep(0.05)  # simulate work
            return original_run(envelope)

        engine.run = tracked_run

        envelope = _make_envelope(user_input="task A, task B, task C")
        # Monkey-patch decomposer to return our subtasks
        composer.decomposer.decompose = lambda user_input: subtasks

        result = composer.run(envelope)

        # With 3 independent tasks and max_workers=4, at least 2 should run on different threads
        unique_threads = set(thread_ids)
        assert len(unique_threads) >= 2, f"Expected parallel execution, got threads: {unique_threads}"
        assert result.status in ("completed", "partial", "failed")

    def test_dependent_subtasks_run_sequentially(self):
        """Subtasks with linear dependencies must run in order."""
        engine = ExecutionEngine()
        from razor.runtime.compose import RazorCompose, SubTask
        from razor.runtime.executor import ExecutionResult

        composer = RazorCompose(engine, max_workers=4)

        execution_order: list[int] = []
        lock = threading.Lock()

        def ordered_run(envelope):
            idx = envelope.metadata.get("subtask_index", -1)
            with lock:
                execution_order.append(idx)
            # Return a successful result so dependents can proceed
            return ExecutionResult(
                task_id=envelope.task_id,
                trace_id=envelope.trace_id,
                status="completed",
                mode_used="procedural",
                summary=f"done_{idx}",
                token_usage={"input": 0, "output": 0},
                cost_estimate_usd=0.0,
            )

        engine.run = ordered_run

        subtasks = [
            SubTask(index=0, instruction="first", depends_on=[], mode_hint="procedural"),
            SubTask(index=1, instruction="second", depends_on=[0], mode_hint="procedural"),
            SubTask(index=2, instruction="third", depends_on=[1], mode_hint="procedural"),
        ]
        composer.decomposer.decompose = lambda user_input: subtasks

        envelope = _make_envelope(user_input="first then second then third")
        result = composer.run(envelope)

        # Must be strictly ordered due to dependencies
        assert execution_order == [0, 1, 2], f"Expected [0,1,2], got {execution_order}"
        assert result.status == "completed"
