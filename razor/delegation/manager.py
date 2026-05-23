"""Delegation manager — spawns isolated subagent tasks via the execution engine."""

from __future__ import annotations

import threading
import time
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from razor.runtime.planner import TaskEnvelope

if TYPE_CHECKING:
    from razor.delegation.policy import DelegationPolicy


@dataclass
class SubAgentTask:
    """Describes a task to be delegated to a subagent."""

    task_id: str = field(default_factory=lambda: str(uuid4()))
    goal: str = ""
    context: str = ""
    allowed_tools: list[str] | None = None
    parent_session_id: str | None = None
    depth: int = 0
    timeout_seconds: int = 300
    tenant_id: str = "global"


@dataclass
class SubAgentResult:
    """Outcome returned by a completed (or failed) subagent."""

    task_id: str
    status: str  # completed | failed | timeout | interrupted
    summary: str = ""
    tokens_used: int = 0
    cost_usd: float = 0.0
    duration_seconds: float = 0.0
    error: str | None = None
    trace_id: str | None = None


class DelegationManager:
    """Spawns and manages subagent tasks with concurrency control and depth limits.

    Wraps :class:`ExecutionEngine` to run isolated sub-tasks.  Each sub-task
    gets its own :class:`TaskEnvelope` and fresh session so that intermediate
    state is never leaked to the parent.
    """

    def __init__(
        self,
        engine: Any,
        max_concurrent: int = 3,
        max_spawn_depth: int = 1,
        policy: DelegationPolicy | None = None,
    ) -> None:
        """Initialise the delegation manager.

        Args:
            engine: An :class:`ExecutionEngine` instance (or compatible mock).
            max_concurrent: Maximum number of tasks that may run in parallel.
            max_spawn_depth: Maximum allowed delegation depth (raises if exceeded).
            policy: Optional :class:`DelegationPolicy` for tool/depth enforcement.
        """
        self.engine = engine
        self.max_concurrent = max_concurrent
        self.max_spawn_depth = max_spawn_depth
        self.policy = policy
        self._lock = threading.Lock()
        self.active_tasks: dict[str, SubAgentTask] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def delegate(self, task: SubAgentTask) -> SubAgentResult:
        """Run a single delegated task with timeout enforcement.

        Args:
            task: The :class:`SubAgentTask` describing what to execute.

        Returns:
            A :class:`SubAgentResult` with the outcome.

        Raises:
            RecursionError: If ``task.depth`` exceeds ``max_spawn_depth``.
        """
        if task.depth > self.max_spawn_depth:
            raise RecursionError(
                f"Task depth {task.depth} exceeds max_spawn_depth {self.max_spawn_depth}"
            )
        if self.policy:
            passed, reason = self.policy.validate(task)
            if not passed:
                return SubAgentResult(
                    task_id=task.task_id,
                    status="failed",
                    summary="",
                    error=f"Policy rejected: {reason}",
                )
        # Enforce timeout via a temporary single-worker executor
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self._execute_task, task)
            try:
                return future.result(timeout=task.timeout_seconds)
            except TimeoutError:
                future.cancel()
                return SubAgentResult(
                    task_id=task.task_id,
                    status="timeout",
                    summary="",
                    error=f"Task timed out after {task.timeout_seconds}s",
                )
            except CancelledError:
                return SubAgentResult(
                    task_id=task.task_id,
                    status="interrupted",
                    summary="",
                    error="Task was cancelled",
                )

    def delegate_batch(self, tasks: list[SubAgentTask]) -> list[SubAgentResult]:
        """Execute a batch of tasks concurrently with timeout enforcement.

        Uses a :class:`ThreadPoolExecutor` whose pool size is capped at
        ``max_concurrent``.  Each task is validated against the configured
        :class:`DelegationPolicy` (if any) before execution.

        Args:
            tasks: A list of :class:`SubAgentTask` objects.

        Returns:
            A list of :class:`SubAgentResult` objects in the same order as
            *tasks*.
        """
        for t in tasks:
            if t.depth > self.max_spawn_depth:
                raise RecursionError(
                    f"Task depth {t.depth} exceeds max_spawn_depth {self.max_spawn_depth}"
                )
            if self.policy:
                passed, reason = self.policy.validate(t)
                if not passed:
                    # Pre-reject: fill all remaining results with a sentinel
                    # so we can fail fast without spawning pool threads.
                    raise ValueError(f"Policy rejected task {t.task_id}: {reason}")

        results: list[SubAgentResult] = [SubAgentResult(task_id="", status="pending")] * len(tasks)

        with ThreadPoolExecutor(max_workers=self.max_concurrent) as pool:
            future_to_idx: dict[Future, int] = {}
            for idx, task in enumerate(tasks):
                future = pool.submit(self._execute_task, task)
                future_to_idx[future] = idx

            for future in future_to_idx:
                idx = future_to_idx[future]
                try:
                    results[idx] = future.result(timeout=tasks[idx].timeout_seconds)
                except TimeoutError:
                    future.cancel()
                    results[idx] = SubAgentResult(
                        task_id=tasks[idx].task_id,
                        status="timeout",
                        summary="",
                        error=f"Task timed out after {tasks[idx].timeout_seconds}s",
                    )
                except CancelledError:
                    results[idx] = SubAgentResult(
                        task_id=tasks[idx].task_id,
                        status="interrupted",
                        summary="",
                        error="Task was cancelled",
                    )
                except Exception as exc:  # noqa: BLE001
                    results[idx] = SubAgentResult(
                        task_id=tasks[idx].task_id,
                        status="failed",
                        summary="",
                        error=str(exc),
                    )

        return results

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_envelope(self, task: SubAgentTask) -> TaskEnvelope:
        """Build an isolated :class:`TaskEnvelope` for a subagent task.

        The envelope combines ``goal`` and ``context`` into ``user_input``,
        carries the ``tenant_id`` and gets a fresh session / trace id so that
        intermediate state is never shared with the parent.  Policy
        constraints (blocked tools, allowlist narrowing) are injected when a
        :class:`DelegationPolicy` is configured.
        """
        user_input = task.goal
        if task.context:
            user_input = f"{task.goal}\n\nContext:\n{task.context}"

        constraints: dict[str, Any] = {}
        if task.allowed_tools is not None:
            constraints["allowed_tools"] = task.allowed_tools

        # Inject policy-level constraints (blocklist, allowlist narrowing)
        if self.policy:
            constraints.update(self.policy.effective_constraints(task))

        return TaskEnvelope(
            user_input=user_input,
            source="delegation",
            task_id=task.task_id,
            trace_id=str(uuid4()),
            constraints=constraints,
            metadata={
                "tenant_id": task.tenant_id,
                "parent_session_id": task.parent_session_id,
                "depth": task.depth,
                "delegation": True,
            },
        )

    def _execute_task(self, task: SubAgentTask) -> SubAgentResult:
        """Execute a single task, wrapping the engine with error handling.

        Args:
            task: The task to execute.

        Returns:
            A :class:`SubAgentResult` summarising the outcome.
        """
        with self._lock:
            self.active_tasks[task.task_id] = task
        start = time.perf_counter()
        try:
            envelope = self._build_envelope(task)
            result = self.engine.run(envelope)

            duration = time.perf_counter() - start
            token_usage = getattr(result, "token_usage", {}) or {}
            tokens_in = token_usage.get("input", 0)
            tokens_out = token_usage.get("output", 0)

            return SubAgentResult(
                task_id=task.task_id,
                status=getattr(result, "status", "completed"),
                summary=getattr(result, "summary", ""),
                tokens_used=tokens_in + tokens_out,
                cost_usd=getattr(result, "cost_estimate_usd", 0.0),
                duration_seconds=round(duration, 3),
                trace_id=getattr(result, "trace_id", None),
            )

        except TimeoutError:
            duration = time.perf_counter() - start
            return SubAgentResult(
                task_id=task.task_id,
                status="timeout",
                summary="",
                duration_seconds=round(duration, 3),
                error=f"Task timed out after {task.timeout_seconds}s",
            )

        except Exception as exc:  # noqa: BLE001
            duration = time.perf_counter() - start
            return SubAgentResult(
                task_id=task.task_id,
                status="failed",
                summary="",
                duration_seconds=round(duration, 3),
                error=str(exc),
            )

        finally:
            with self._lock:
                self.active_tasks.pop(task.task_id, None)
