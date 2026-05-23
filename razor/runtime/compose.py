"""RazorCompose — multi-step task decomposition and orchestration."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SubTask:
    index: int
    instruction: str
    depends_on: list[int] = field(default_factory=list)
    mode_hint: str = "hybrid"       # procedural | hybrid | agentic
    model_hint: str = "free"        # free | premium
    result: Any = None
    status: str = "pending"         # pending | running | completed | failed | skipped


@dataclass
class ComposeResult:
    task_id: str
    subtasks: list[SubTask]
    outputs: list[str]
    total_cost_usd: float
    total_tokens: int
    tokens_saved: int
    summary: str
    status: str  # completed | partial | failed


class TaskDecomposer:
    """Split a complex task into ordered sub-tasks."""

    DECOMPOSE_TRIGGERS = [
        "then", "and then", "after that", "next", "finally", "first",
        "step 1", "step 2", ",", ";", "audit", "fix", "test", "deploy",
        "lalu", "kemudian", "setelah itu", "pertama", "terakhir",
    ]

    def should_decompose(self, user_input: str) -> bool:
        text = user_input.lower()
        hits = sum(1 for t in self.DECOMPOSE_TRIGGERS if t in text)
        verbs = re.findall(r"\b(audit|fix|test|deploy|analyze|build|write|check|"
                           r"cek|benerin|bikin|deploy|audit|tulis|analisis)\b", text)
        numbered = len(re.findall(r"(?:^|\n)\s*\d+[\.)]\s+", text))
        bullets = len(re.findall(r"(?:^|\n)\s*[\-*]\s+", text))
        return hits >= 2 or len(verbs) >= 2 or numbered >= 2 or bullets >= 2

    def decompose(self, user_input: str) -> list[SubTask]:
        """Split by explicit sequence markers, bullets, numbering, or connectors."""
        items = self._extract_sequence_items(user_input)
        if not items:
            items = self._split_connectors(user_input)
        if not items:
            items = [user_input.strip()]

        subtasks: list[SubTask] = []
        for idx, instruction in enumerate(items):
            mode, model = self._hint(instruction)
            deps = [idx - 1] if idx > 0 else []
            subtasks.append(SubTask(
                index=idx,
                instruction=instruction,
                depends_on=deps,
                mode_hint=mode,
                model_hint=model,
            ))
        return subtasks

    def _extract_sequence_items(self, user_input: str) -> list[str]:
        lines = [line.strip() for line in user_input.splitlines() if line.strip()]
        if not lines:
            return []

        extracted: list[str] = []
        for line in lines:
            match = re.match(r"^(?:\d+[\.)]|[-*])\s+(.*)$", line)
            if match:
                extracted.append(match.group(1).strip())
        if len(extracted) >= 2:
            return extracted
        return []

    def _split_connectors(self, user_input: str) -> list[str]:
        splitters = r"\b(then|and then|after that|next|finally|first|lalu|kemudian|setelah itu)\b|;"
        parts = [p.strip() for p in re.split(splitters, user_input, flags=re.IGNORECASE) if p.strip()]
        connector_words = {"then", "and then", "after that", "next", "finally", "first",
                           "lalu", "kemudian", "setelah itu", ";"}
        tasks = [p for p in parts if p.lower() not in connector_words and len(p) > 5]
        if len(tasks) <= 1:
            tasks = [p.strip() for p in user_input.split(",") if len(p.strip()) > 5]
        return tasks

    def _hint(self, instruction: str) -> tuple[str, str]:
        text = instruction.lower()
        if any(w in text for w in ["deploy", "delete", "destroy", "send", "publish"]):
            return "agentic", "premium"
        if any(w in text for w in ["analyze", "design", "architecture", "audit", "debug"]):
            return "hybrid", "free"
        if any(w in text for w in ["summarize", "ringkas", "cek", "check", "list"]):
            return "hybrid", "free"
        return "hybrid", "free"


class RazorCompose:
    """Orchestrate multi-step task execution with DAG-aware dependency scheduling.

    Parallel-execution capable: subtasks at the same DAG depth (i.e. all dependencies
    satisfied at the same wave) run concurrently via :class:`ThreadPoolExecutor`.
    Thread-safety relies on ``ExecutionEngine.run`` being re-entrant — which is the
    contract enforced by Phase 4a.1 (no shared mutable tenant state) and 4a.2 (budget
    deduction lock).
    """

    DEFAULT_MAX_WORKERS = 4

    def __init__(self, engine, max_workers: int | None = None):
        self.engine = engine
        self.decomposer = TaskDecomposer()
        # Allow override via config without breaking existing call sites
        cfg_workers: int | None = None
        cfg = getattr(engine, "config", None)
        if cfg is not None:
            compose_cfg = getattr(cfg, "compose", None)
            if compose_cfg is not None:
                cfg_workers = getattr(compose_cfg, "max_workers", None)
        self.max_workers = int(max_workers or cfg_workers or self.DEFAULT_MAX_WORKERS)

    def run(self, envelope, parent_trace_id: str | None = None) -> ComposeResult:
        subtasks = self.decomposer.decompose(envelope.user_input)

        if len(subtasks) <= 1:
            return self._run_single(subtasks[0], envelope, parent_trace_id)

        return self._execute_dag(subtasks, envelope, parent_trace_id)

    # ------------------------------------------------------------------
    # Single subtask fast-path
    # ------------------------------------------------------------------

    def _run_single(self, sub: SubTask, envelope, parent_trace_id: str | None) -> ComposeResult:
        from razor.runtime.planner import TaskEnvelope

        sub_envelope = TaskEnvelope(
            user_input=sub.instruction,
            source="compose",
            constraints={"forced_mode": sub.mode_hint},
            metadata={
                "parent_trace_id": parent_trace_id,
                "subtask_index": sub.index,
                "depends_on": sub.depends_on,
                "tenant_id": (envelope.metadata or {}).get("tenant_id", "system"),
            },
        )
        sub.status = "running"
        result = self.engine.run(sub_envelope)
        sub.status = result.status
        sub.result = result.summary
        return ComposeResult(
            task_id=envelope.task_id,
            subtasks=[sub],
            outputs=[result.summary or ""],
            total_cost_usd=result.cost_estimate_usd,
            total_tokens=result.token_usage.get("input", 0) + result.token_usage.get("output", 0),
            tokens_saved=result.saved_tokens_estimate,
            summary="1/1 subtask completed" if result.status in ("completed", "partial") else "1/1 subtask failed",
            status=result.status,
        )

    # ------------------------------------------------------------------
    # DAG-aware parallel scheduler
    # ------------------------------------------------------------------

    def _execute_dag(self, subtasks: list[SubTask], envelope, parent_trace_id: str | None) -> ComposeResult:
        """Execute subtasks respecting dependency graph.

        - Topological ordering: only run a task when all its depends_on are completed.
        - Failure propagation: if a task fails, all transitive dependents are skipped.
        - Ready tasks at the same wave run in parallel via ThreadPoolExecutor (bounded
          by ``self.max_workers``).
        """
        from razor.runtime.planner import TaskEnvelope

        task_map: dict[int, SubTask] = {st.index: st for st in subtasks}
        completed: set[int] = set()
        failed: set[int] = set()
        skipped: set[int] = set()
        outputs_map: dict[int, str] = {}
        total_cost = 0.0
        total_tokens = 0
        tokens_saved = 0
        tenant_id = (envelope.metadata or {}).get("tenant_id", "system")

        # Build reverse-dependency map: which tasks depend on each task
        dependents: dict[int, list[int]] = {st.index: [] for st in subtasks}
        for st in subtasks:
            for dep_idx in st.depends_on:
                if dep_idx in dependents:
                    dependents[dep_idx].append(st.index)

        def mark_skipped_recursive(idx: int) -> None:
            if idx in skipped or idx in completed or idx in failed:
                return
            skipped.add(idx)
            task_map[idx].status = "skipped"
            task_map[idx].result = "[SKIPPED] dependency failed"
            for child_idx in dependents.get(idx, []):
                mark_skipped_recursive(child_idx)

        def get_ready() -> list[SubTask]:
            return [
                st for st in subtasks
                if st.index not in completed
                and st.index not in failed
                and st.index not in skipped
                and all(dep in completed for dep in st.depends_on)
            ]

        def build_envelope_for(sub: SubTask) -> Any:
            instruction = sub.instruction
            dep_outputs = [outputs_map[d] for d in sub.depends_on if d in outputs_map]
            if dep_outputs:
                ctx = " | ".join(o[:200] for o in dep_outputs)
                instruction = f"[Context: {ctx}]\n{instruction}"
            return TaskEnvelope(
                user_input=instruction,
                source="compose",
                constraints={"forced_mode": sub.mode_hint},
                metadata={
                    "parent_trace_id": parent_trace_id,
                    "subtask_index": sub.index,
                    "depends_on": sub.depends_on,
                    "tenant_id": tenant_id,
                },
            )

        def run_one(sub: SubTask):
            sub.status = "running"
            sub_envelope = build_envelope_for(sub)
            try:
                result = self.engine.run(sub_envelope)
                return sub, result, None
            except Exception as exc:
                return sub, None, exc

        # Execute in topological waves
        while True:
            ready = get_ready()
            if not ready:
                break

            wave_workers = max(1, min(self.max_workers, len(ready)))
            results: list[tuple[SubTask, Any, Exception | None]] = []
            if wave_workers == 1 or len(ready) == 1:
                # Single-task wave: skip executor overhead
                results.append(run_one(ready[0]))
            else:
                with ThreadPoolExecutor(
                    max_workers=wave_workers, thread_name_prefix="compose"
                ) as pool:
                    futs = {pool.submit(run_one, st): st for st in ready}
                    for fut in as_completed(futs):
                        results.append(fut.result())

            # Fold wave results sequentially (single-thread ownership of accumulators)
            for sub, result, exc in results:
                if exc is not None:
                    sub.status = "failed"
                    sub.result = str(exc)
                    failed.add(sub.index)
                    mark_skipped_recursive(sub.index)
                    continue

                sub.status = result.status
                sub.result = result.summary
                outputs_map[sub.index] = result.summary or sub.instruction
                total_cost += result.cost_estimate_usd
                total_tokens += result.token_usage.get("input", 0) + result.token_usage.get("output", 0)
                tokens_saved += result.saved_tokens_estimate

                if result.status in ("completed", "partial"):
                    completed.add(sub.index)
                else:
                    failed.add(sub.index)
                    mark_skipped_recursive(sub.index)

        # Final sweep: any task not reached is skipped
        for st in subtasks:
            if st.index not in completed and st.index not in failed and st.index not in skipped:
                skipped.add(st.index)
                st.status = "skipped"
                st.result = "[SKIPPED] unreachable"

        ordered_outputs = [outputs_map.get(st.index, f"[{st.status.upper()}]") for st in subtasks]
        completed_count = len(completed)
        total = len(subtasks)
        if completed_count == total:
            overall = "completed"
        elif completed_count > 0:
            overall = "partial"
        else:
            overall = "failed"

        return ComposeResult(
            task_id=envelope.task_id,
            subtasks=subtasks,
            outputs=ordered_outputs,
            total_cost_usd=total_cost,
            total_tokens=total_tokens,
            tokens_saved=tokens_saved,
            summary=f"{completed_count}/{total} subtasks completed (failed={len(failed)}, skipped={len(skipped)})",
            status=overall,
        )
