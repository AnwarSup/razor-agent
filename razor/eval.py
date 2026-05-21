"""RazorEval — offline evaluation suite for tasks/providers."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from razor.runtime.planner import TaskEnvelope


@dataclass
class EvalCase:
    task: str
    expected_status: str = "completed"
    forced_mode: str | None = None


@dataclass
class EvalResult:
    task: str
    status: str
    expected_status: str
    passed: bool
    cost_usd: float
    tokens_in: int
    tokens_out: int
    verification_status: str
    provider: str | None
    model: str | None


class RazorEval:
    """Run repeatable evaluation cases against Razor engine."""

    def __init__(self, engine):
        self.engine = engine

    def run_cases(self, cases: list[EvalCase]) -> list[EvalResult]:
        results: list[EvalResult] = []
        for case in cases:
            envelope = TaskEnvelope(user_input=case.task, source="eval")
            if case.forced_mode:
                envelope.constraints["forced_mode"] = case.forced_mode
            result = self.engine.run(envelope)
            results.append(EvalResult(
                task=case.task,
                status=result.status,
                expected_status=case.expected_status,
                passed=result.status == case.expected_status,
                cost_usd=result.cost_estimate_usd,
                tokens_in=result.token_usage.get("input", 0),
                tokens_out=result.token_usage.get("output", 0),
                verification_status=result.verification.get("status", "unknown"),
                provider=result.provider_used,
                model=result.model_used,
            ))
        return results

    def summary(self, results: list[EvalResult]) -> dict[str, Any]:
        total = len(results)
        passed = sum(1 for r in results if r.passed)
        return {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "pass_rate": passed / total if total else 0.0,
            "total_cost_usd": sum(r.cost_usd for r in results),
            "total_tokens": sum(r.tokens_in + r.tokens_out for r in results),
        }

    def export_json(self, results: list[EvalResult], path: str) -> str:
        target = Path(path)
        data = [r.__dict__ for r in results]
        target.write_text(json.dumps(data, indent=2))
        return str(target)

    def export_csv(self, results: list[EvalResult], path: str) -> str:
        target = Path(path)
        with open(target, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(results[0].__dict__.keys()) if results else ["task"])
            writer.writeheader()
            for r in results:
                writer.writerow(r.__dict__)
        return str(target)
