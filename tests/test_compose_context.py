"""Tests for RazorCompose and RazorContext."""

from razor.memory.context import RazorContext
from razor.runtime.compose import TaskDecomposer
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


def test_task_decomposer_numbered_list_and_dependencies():
    d = TaskDecomposer()
    tasks = d.decompose("1. audit codebase\n2. fix bugs\n3. write tests")
    assert len(tasks) == 3
    assert tasks[0].depends_on == []
    assert tasks[1].depends_on == [0]
    assert tasks[2].depends_on == [1]


def test_task_decomposer_bullets_and_hints():
    d = TaskDecomposer()
    tasks = d.decompose("- audit codebase\n- fix bugs\n- deploy release")
    assert len(tasks) == 3
    assert tasks[2].mode_hint == "agentic"
    assert tasks[2].model_hint == "premium"


def test_compose_runs_subtasks():
    engine = ExecutionEngine()
    engine.register_provider(MiMoProvider(is_free=True))
    envelope = TaskEnvelope(user_input="summarize logs, fix errors, check output")
    result = engine.compose(envelope)
    assert result.status in ("completed", "partial", "failed")
    assert len(result.subtasks) >= 2
    assert result.total_tokens >= 0
    assert all(hasattr(st, "depends_on") for st in result.subtasks)


# --- RazorContext tests ---

# --- Phase 2c: strict planner + DAG + engine-compose tests ---

def test_planner_populates_subtasks_for_multistep():
    """Planner must set needs_decomposition=True and populate subtasks."""
    from razor.runtime.planner import ExecutionPlanner, TaskEnvelope

    planner = ExecutionPlanner()
    envelope = TaskEnvelope(user_input="1. audit codebase\n2. fix bugs\n3. write tests")
    plan = planner.plan(envelope)
    assert plan.needs_decomposition is True
    assert len(plan.subtasks) == 3
    assert plan.subtasks[0]["depends_on"] == []
    assert plan.subtasks[1]["depends_on"] == [0]
    assert plan.subtasks[2]["depends_on"] == [1]
    assert "decomposed into 3 subtasks" in plan.reasoning_summary


def test_planner_no_decomposition_for_single_task():
    """Simple single-step input must NOT trigger decomposition."""
    from razor.runtime.planner import ExecutionPlanner, TaskEnvelope

    planner = ExecutionPlanner()
    envelope = TaskEnvelope(user_input="summarize this log")
    plan = planner.plan(envelope)
    assert plan.needs_decomposition is False
    assert plan.subtasks == []


def test_planner_decomposition_with_connector_input():
    """Connector-separated input should trigger decomposition."""
    from razor.runtime.planner import ExecutionPlanner, TaskEnvelope

    planner = ExecutionPlanner()
    envelope = TaskEnvelope(user_input="audit codebase then fix bugs then write tests")
    plan = planner.plan(envelope)
    assert plan.needs_decomposition is True
    assert len(plan.subtasks) >= 2


def test_engine_auto_compose_route():
    """engine.run() must route to compose path when needs_decomposition=True."""
    from unittest.mock import MagicMock
    from razor.runtime.engine import ExecutionEngine
    from razor.runtime.compose import ComposeResult, SubTask
    from razor.runtime.planner import ExecutionPlan, TaskEnvelope

    engine = ExecutionEngine()

    # Force planner to return decomposition plan
    fake_plan = ExecutionPlan(
        mode="hybrid",
        selected_model="free",
        needs_decomposition=True,
        subtasks=[{"index": 0, "instruction": "step 1", "depends_on": [], "mode_hint": "hybrid", "model_hint": "free"}],
    )
    engine.planner.plan = MagicMock(return_value=fake_plan)
    engine.policy.evaluate = MagicMock(return_value=MagicMock(status="allow", applied_rules=[], reasons=[]))

    # Mock compose to return a known ComposeResult
    fake_compose = ComposeResult(
        task_id="compose-1",
        subtasks=[SubTask(index=0, instruction="step 1", depends_on=[], status="completed", result="done")],
        outputs=["done"],
        total_cost_usd=0.0,
        total_tokens=100,
        tokens_saved=50,
        summary="1/1 subtask completed",
        status="completed",
    )
    engine.compose = MagicMock(return_value=fake_compose)

    envelope = TaskEnvelope(user_input="1. step one\n2. step two")
    result = engine.run(envelope)

    # Should have gone through compose path
    engine.compose.assert_called_once()
    assert result.status == "completed"
    assert result.mode_used == "compose"
    assert result.metadata["subtasks_count"] == 1
    assert result.saved_tokens_estimate == 50


def test_dag_skips_dependents_on_failure():
    """When a subtask fails, all transitive dependents must be skipped."""
    from unittest.mock import MagicMock
    from razor.runtime.compose import RazorCompose, SubTask
    from razor.runtime.planner import TaskEnvelope
    from razor.runtime.executor import ExecutionResult

    engine = MagicMock()

    # Subtask 0 succeeds, subtask 1 fails — subtask 2 must be skipped
    def mock_run(envelope):
        idx = envelope.metadata.get("subtask_index", 0)
        if idx == 0:
            return ExecutionResult(task_id="t0", trace_id="tr", status="completed", mode_used="hybrid", summary="step 0 done")
        elif idx == 1:
            return ExecutionResult(task_id="t1", trace_id="tr", status="failed", mode_used="hybrid", summary="step 1 error", failure={"reason": "boom"})
        else:
            # Should never reach here — 2 should be skipped
            raise AssertionError("Subtask 2 should have been skipped, not executed!")

    engine.run = mock_run

    compose = RazorCompose(engine)
    # Override decomposer to return specific subtasks with linear deps
    compose.decomposer = MagicMock()
    compose.decomposer.decompose.return_value = [
        SubTask(index=0, instruction="step zero", depends_on=[]),
        SubTask(index=1, instruction="step one", depends_on=[0]),
        SubTask(index=2, instruction="step two", depends_on=[1]),
    ]

    envelope = TaskEnvelope(user_input="step zero then step one then step two")
    result = compose.run(envelope)

    assert result.subtasks[0].status == "completed"
    assert result.subtasks[1].status == "failed"
    assert result.subtasks[2].status == "skipped"
    assert result.status == "partial"
    assert "skipped=1" in result.summary


def test_dag_independent_tasks_both_run():
    """Independent subtasks (no deps between them) must both execute."""
    from unittest.mock import MagicMock
    from razor.runtime.compose import RazorCompose, SubTask
    from razor.runtime.planner import TaskEnvelope
    from razor.runtime.executor import ExecutionResult

    engine = MagicMock()
    executed_indices = []

    def mock_run(envelope):
        idx = envelope.metadata.get("subtask_index", 0)
        executed_indices.append(idx)
        return ExecutionResult(task_id=f"t{idx}", trace_id="tr", status="completed", mode_used="hybrid", summary=f"done {idx}")

    engine.run = mock_run

    compose = RazorCompose(engine)
    compose.decomposer = MagicMock()
    compose.decomposer.decompose.return_value = [
        SubTask(index=0, instruction="task A", depends_on=[]),
        SubTask(index=1, instruction="task B", depends_on=[]),  # no deps — independent
    ]

    envelope = TaskEnvelope(user_input="task A and task B")
    result = compose.run(envelope)

    assert len(executed_indices) == 2
    assert 0 in executed_indices and 1 in executed_indices
    assert result.status == "completed"
    assert result.subtasks[0].status == "completed"
    assert result.subtasks[1].status == "completed"


def test_dag_context_carries_dependency_output():
    """Dependent subtask must receive context from completed parent output."""
    from unittest.mock import MagicMock
    from razor.runtime.compose import RazorCompose, SubTask
    from razor.runtime.planner import TaskEnvelope
    from razor.runtime.executor import ExecutionResult

    captured_inputs = []

    def mock_run(envelope):
        captured_inputs.append(envelope.user_input)
        idx = envelope.metadata.get("subtask_index", 0)
        return ExecutionResult(task_id=f"t{idx}", trace_id="tr", status="completed", mode_used="hybrid", summary=f"output_{idx}")

    engine = MagicMock()
    engine.run = mock_run

    compose = RazorCompose(engine)
    compose.decomposer = MagicMock()
    compose.decomposer.decompose.return_value = [
        SubTask(index=0, instruction="build the project", depends_on=[]),
        SubTask(index=1, instruction="run tests", depends_on=[0]),
    ]

    envelope = TaskEnvelope(user_input="build the project then run tests")
    compose.run(envelope)

    # Second task's input must contain context from first task's output
    assert len(captured_inputs) == 2
    assert "[Context:" in captured_inputs[1]
    assert "output_0" in captured_inputs[1]


def test_engine_compose_to_execution_result_conversion():
    """_compose_to_execution_result must faithfully convert all fields."""
    from razor.runtime.engine import ExecutionEngine
    from razor.runtime.compose import ComposeResult, SubTask
    from razor.runtime.planner import ExecutionPlan, TaskEnvelope

    engine = ExecutionEngine()
    compose_result = ComposeResult(
        task_id="ct-1",
        subtasks=[
            SubTask(index=0, instruction="a", depends_on=[], status="completed", result="ok"),
            SubTask(index=1, instruction="b", depends_on=[0], status="failed", result="err"),
        ],
        outputs=["ok", "err"],
        total_cost_usd=0.15,
        total_tokens=3000,
        tokens_saved=500,
        summary="1/2 subtasks completed (failed=1, skipped=0)",
        status="partial",
    )
    envelope = TaskEnvelope(user_input="a then b")
    plan = ExecutionPlan(mode="hybrid", needs_decomposition=True, subtasks=[{}, {}])

    result = engine._compose_to_execution_result(compose_result, envelope, plan)

    assert result.task_id == envelope.task_id
    assert result.status == "partial"
    assert result.mode_used == "compose"
    assert result.cost_estimate_usd == 0.15
    assert result.token_usage["input"] == 3000
    assert result.saved_tokens_estimate == 500
    assert result.metadata["subtasks_count"] == 2
    assert result.metadata["subtask_statuses"] == ["completed", "failed"]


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
