"""Tests for RazorBench, RazorGuard, and RazorReplay."""

from razor.observability.bench import BenchRecord, RazorBench
from razor.observability.replay import RazorReplay
from razor.observability.tracer import Tracer
from razor.policy.razorguard import RazorGuard
from razor.runtime.planner import ExecutionPlan, TaskEnvelope


def test_razorbench_records_and_ranks(tmp_path):
    bench = RazorBench(db_path=str(tmp_path / "bench.db"))
    bench.record(BenchRecord("cheap", "m1", "debugging", True, 0.9, 100, 0.01, 10, 20))
    bench.record(BenchRecord("expensive", "m2", "debugging", True, 0.95, 100, 1.0, 10, 20))
    ranked = bench.rank(task_type="debugging")
    assert ranked[0]["provider"] == "cheap"


def test_razorbench_stats_and_best_provider(tmp_path):
    bench = RazorBench(db_path=str(tmp_path / "bench.db"))
    bench.record(BenchRecord("fast", "m1", "coding", True, 0.9, 90, 0.20, 10, 20))
    bench.record(BenchRecord("cheap", "m2", "coding", True, 0.9, 150, 0.01, 10, 20))
    bench.record(BenchRecord("cheap", "m2", "coding", False, 0.0, 200, 0.01, 10, 20))
    stats = bench.stats(task_type="coding")

    assert stats[0]["provider"] == "fast"
    assert stats[0]["total_runs"] == 1
    assert stats[0]["success_rate"] == 1.0
    assert bench.best_provider(task_type="coding")["provider"] == "fast"


def test_razorguard_blocks_side_effect_when_disabled():
    guard = RazorGuard()
    env = TaskEnvelope(user_input="delete production files", constraints={"allow_side_effects": False})
    plan = ExecutionPlan(mode="agentic", selected_model="premium", estimated_cost_usd=0.1)
    decision = guard.evaluate(env, plan)
    assert decision.status == "deny"
    assert "side_effect_block" in decision.rules


def test_razorreplay_timeline(tmp_path):
    tracer = Tracer(db_path=str(tmp_path / "traces.db"))
    tracer.emit({"trace_id": "t1", "task_id": "task1", "component": "planner", "event": "planner_event", "status": "ok"})
    replay = RazorReplay(tracer)
    summary = replay.dry_run_summary("t1")
    assert summary["steps"] == 1
    assert summary["replayable"] is True
