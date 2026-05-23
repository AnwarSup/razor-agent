"""RazorCut Engine orchestration."""

from __future__ import annotations

from dataclasses import dataclass

from .audit import SavingsReport
from .budgeter import PromptBudget, PromptBudgeter
from .cache import SemanticPromptCache
from .compressor import CompressionResult, ContextCompressor
from .escalation import EscalationDecision, PremiumEscalationGate


@dataclass
class RazorCutResult:
    prompt: str
    compression: CompressionResult
    budget: PromptBudget
    escalation: EscalationDecision
    savings: SavingsReport
    cache_key: str | None = None
    cache_hit: bool = False


class RazorCutEngine:
    """Universal pre-call optimizer for every provider and model."""

    def __init__(self):
        self.compressor = ContextCompressor()
        self.budgeter = PromptBudgeter()
        self.cache = SemanticPromptCache()
        self.escalation = PremiumEscalationGate()

    def prepare(
        self,
        task: str,
        raw_context: str,
        mode: str,
        provider=None,
        task_profile: dict | None = None,
        confidence: float = 0.5,
    ) -> RazorCutResult:
        task_profile = task_profile or {}
        budget = self.budgeter.budget(mode, provider=provider, task_profile=task_profile)
        cost_per_1k = float(getattr(provider, "cost_per_1k_tokens_usd", 0.0) or 0.0)

        cache_key_stable = self.cache.key(task, raw_context)
        cache_hit = self.cache.get(task, raw_context)
        if cache_hit:
            raw_context = f"[RAZORCUT_CACHE_HIT:{cache_hit.key}]\n{cache_hit.summary}"

        compression = self.compressor.compress(
            raw_context,
            max_tokens=budget.max_input_tokens or 1,
            task_hint=task,
        )
        decision = self.escalation.decide(
            mode=mode,
            complexity=float(task_profile.get("complexity", 0.5)),
            confidence=confidence,
            compressed_tokens=compression.compressed_tokens,
        )
        savings = SavingsReport.from_tokens(
            raw_tokens=compression.raw_tokens + (cache_hit.tokens_saved if cache_hit else 0),
            compressed_tokens=compression.compressed_tokens,
            cost_per_1k_tokens_usd=cost_per_1k,
            strategy=compression.strategy,
        )
        prompt = self._build_prompt(task, compression.compressed_text, budget, decision)
        cache_key = self.cache.put(task, raw_context, compression.compressed_text)
        return RazorCutResult(
            prompt=prompt,
            compression=compression,
            budget=budget,
            escalation=decision,
            savings=savings,
            cache_key=cache_key_stable,
            cache_hit=cache_hit is not None,
        )

    def _build_prompt(
        self,
        task: str,
        compressed_context: str,
        budget: PromptBudget,
        decision: EscalationDecision,
    ) -> str:
        return (
            "[RAZORCUT_INSTRUCTIONS]\n"
            "Use compressed context only. Preserve constraints, file paths, errors, addresses, and exact user intent.\n"
            f"Input budget: {budget.max_input_tokens}; output budget: {budget.max_output_tokens}; budget_reason: {budget.reason}.\n"
            f"Premium escalation: {decision.allow_premium}; reason: {decision.reason}.\n\n"
            f"[TASK]\n{task}\n\n"
            f"[COMPRESSED_CONTEXT]\n{compressed_context}"
        )
