"""RazorCompose — multi-step task decomposition and orchestration."""

from __future__ import annotations

import re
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
        # also decompose if multiple verbs
        verbs = re.findall(r"\b(audit|fix|test|deploy|analyze|build|write|check|"
                           r"cek|benerin|bikin|deploy|audit|tulis|analisis)\b", text)
        return hits >= 2 or len(verbs) >= 2

    def decompose(self, user_input: str) -> list[SubTask]:
        """Naively split by connectors; each part becomes a subtask."""
        _connectors = ["then","and then","after that","next","finally","first","lalu","kemudian","setelah itu",";"]
        escaped = [re.escape(c) for c in _connectors]
        splitters = r"\b(?:" + "|".join(escaped) + r")\b"
        parts = [p.strip() for p in re.split(splitters, user_input, flags=re.IGNORECASE) if p.strip()]
        # filter out connector words
        connector_words = {"then", "and then", "after that", "next", "finally", "first",
                           "lalu", "kemudian", "setelah itu", ";"}
        tasks = [p for p in parts if p.lower() not in connector_words and len(p) > 5]

        if len(tasks) <= 1:
            # fallback: split by comma
            tasks = [p.strip() for p in user_input.split(",") if len(p.strip()) > 5]

        if not tasks:
            tasks = [user_input]

        subtasks = []
        for idx, instruction in enumerate(tasks):
            mode, model = self._hint(instruction)
            subtasks.append(SubTask(
                index=idx,
                instruction=instruction,
                depends_on=[idx - 1] if idx > 0 else [],
                mode_hint=mode,
                model_hint=model,
            ))
        return subtasks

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
    """Orchestrate multi-step task execution."""

    def __init__(self, engine):
        self.engine = engine
        self.decomposer = TaskDecomposer()

    def run(self, envelope, parent_trace_id: str | None = None) -> ComposeResult:
        from razor.runtime.planner import TaskEnvelope

        subtasks = self.decomposer.decompose(envelope.user_input)
        outputs: list[str] = []
        total_cost = 0.0
        total_tokens = 0
        tokens_saved = 0
        context_carry = ""

        for sub in subtasks:
            # inject prior output as context prefix
            instruction = sub.instruction
            if context_carry:
                instruction = f"[Context: {context_carry[:400]}]\n{instruction}"

            sub_envelope = TaskEnvelope(
                user_input=instruction,
                source="compose",
                constraints={"forced_mode": sub.mode_hint},
                metadata={"parent_trace_id": parent_trace_id, "subtask_index": sub.index},
            )

            try:
                sub.status = "running"
                result = self.engine.run(sub_envelope)
                sub.status = result.status
                sub.result = result.summary
                outputs.append(result.summary or "")
                total_cost += result.cost_estimate_usd
                total_tokens += result.token_usage.get("input", 0) + result.token_usage.get("output", 0)
                tokens_saved += result.saved_tokens_estimate
                context_carry = result.summary or instruction
            except Exception as exc:
                sub.status = "failed"
                sub.result = str(exc)
                outputs.append(f"[ERROR] {exc}")
                context_carry = ""

        completed = sum(1 for s in subtasks if s.status in ("completed", "partial"))
        overall = "completed" if completed == len(subtasks) else ("partial" if completed > 0 else "failed")

        return ComposeResult(
            task_id=envelope.task_id,
            subtasks=subtasks,
            outputs=outputs,
            total_cost_usd=total_cost,
            total_tokens=total_tokens,
            tokens_saved=tokens_saved,
            summary=f"{completed}/{len(subtasks)} subtasks completed",
            status=overall,
        )
