"""Prompt budget policy for RazorCut Engine."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PromptBudget:
    max_input_tokens: int
    max_output_tokens: int
    reason: str


class PromptBudgeter:
    """Assign compact token budgets before any provider/model call."""

    def budget(self, mode: str, provider=None, task_profile: dict | None = None) -> PromptBudget:
        task_profile = task_profile or {}
        complexity = float(task_profile.get("complexity", 0.5))

        if mode == "procedural":
            return PromptBudget(0, 0, "procedural_no_llm")
        if mode == "hybrid":
            return PromptBudget(900, 160, "hybrid_compact_budget")
        if complexity >= 0.75:
            return PromptBudget(2400, 420, "premium_sniper_budget")
        return PromptBudget(1600, 300, "agentic_compact_budget")
