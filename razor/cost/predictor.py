"""Cost Predictor — predict task cost BEFORE execution.

Uses historical execution data (episodic store + bench) to estimate:
- Token usage (input + output)
- Provider cost
- Execution latency
- Confidence level

Zero external deps — pure Python + sqlite.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

from razor.db import SafeDB


@dataclass
class CostEstimate:
    """Predicted cost for a task."""
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_usd: float
    estimated_latency_ms: float
    confidence: float  # 0.0 - 1.0
    based_on_runs: int  # how many historical runs informed this
    recommended_mode: str  # "procedural", "hybrid", "agentic"
    recommended_provider: str
    savings_vs_premium: float  # how much saved vs always-premium


class CostPredictor:
    """Predict task cost from historical data.

    Usage:
        predictor = CostPredictor(tracer=engine.tracer, bench=engine.bench)
        estimate = predictor.predict("Write a Python web scraper")
        print(f"Est. cost: ${estimate.estimated_cost_usd:.4f}")
    """

    def __init__(self, bench_db_path: str = "~/.config/razor/bench.db",
                 episodic_db_path: str = "~/.config/razor/episodic.db"):
        self.bench_path = bench_db_path
        self.episodic_path = episodic_db_path
        # Load historical data from DBs
        self._history: list[dict[str, Any]] = []
        self._bench_data: list[dict[str, Any]] = []
        self._load_history()
        self._load_bench()

    def _load_history(self) -> None:
        """Load execution history from episodic store."""
        from pathlib import Path
        path = Path(self.episodic_path).expanduser()
        if not path.exists():
            return
        try:
            db = SafeDB(path)
            with db.read() as c:
                rows = c.execute(
                    "SELECT * FROM episodic_traces ORDER BY timestamp DESC LIMIT 500"
                ).fetchall()
            for r in rows:
                self._history.append(dict(r))
        except Exception:
            pass

    def _load_bench(self) -> None:
        """Load benchmark data."""
        from pathlib import Path
        path = Path(self.bench_path).expanduser()
        if not path.exists():
            return
        try:
            db = SafeDB(path)
            with db.read() as c:
                rows = c.execute(
                    "SELECT * FROM bench_records ORDER BY timestamp DESC LIMIT 500"
                ).fetchall()
            for r in rows:
                self._bench_data.append(dict(r))
        except Exception:
            pass

    def predict(self, task_text: str, context_tokens: int = 0) -> CostEstimate:
        """Predict cost for a task before execution."""
        # Task complexity heuristics
        words = len(task_text.split())
        complexity = self._estimate_complexity(task_text)

        # Estimate tokens from task text
        est_input = max(context_tokens, int(words * 1.5))  # ~1.5 tokens per word
        est_output = int(est_input * (0.5 + complexity * 1.5))

        # Match against historical runs
        similar_runs = self._find_similar_runs(task_text)
        if similar_runs:
            avg_input = sum(r.get("token_input", 0) for r in similar_runs) / len(similar_runs)
            avg_output = sum(r.get("token_output", 0) for r in similar_runs) / len(similar_runs)
            avg_cost = sum(r.get("cost_usd", 0) for r in similar_runs) / len(similar_runs)
            avg_latency = sum(r.get("latency_ms", 0) for r in similar_runs) / len(similar_runs)
            # Weight historical data more as we have more runs
            weight = min(0.8, len(similar_runs) * 0.1)
            est_input = int(est_input * (1 - weight) + avg_input * weight)
            est_output = int(est_output * (1 - weight) + avg_output * weight)
            confidence = min(0.95, 0.3 + len(similar_runs) * 0.05)
        else:
            avg_cost = 0.0
            avg_latency = 0
            confidence = 0.2

        # Determine cost
        cost_per_1k = self._get_cost_per_1k(complexity)
        est_cost = (est_input + est_output) / 1000 * cost_per_1k

        # Override with historical if available
        if similar_runs and avg_cost > 0:
            est_cost = est_cost * (1 - min(0.8, len(similar_runs) * 0.1)) + avg_cost * min(0.8, len(similar_runs) * 0.1)

        # Recommend mode
        if complexity < 0.3 and est_cost < 0.001:
            mode = "procedural"
            confidence = max(confidence, 0.8)
        elif complexity < 0.6:
            mode = "hybrid"
        else:
            mode = "agentic"

        # Find best provider from bench
        provider = self._recommend_provider(mode)

        # Premium cost comparison
        premium_cost = (est_input + est_output) / 1000 * 0.03  # ~$0.03/1k for premium
        savings = premium_cost - est_cost

        return CostEstimate(
            estimated_input_tokens=max(1, est_input),
            estimated_output_tokens=max(1, est_output),
            estimated_cost_usd=round(est_cost, 6),
            estimated_latency_ms=round(avg_latency if similar_runs else (500 + complexity * 2000), 0),
            confidence=round(confidence, 2),
            based_on_runs=len(similar_runs),
            recommended_mode=mode,
            recommended_provider=provider,
            savings_vs_premium=round(max(0, savings), 6),
        )

    def _estimate_complexity(self, text: str) -> float:
        """Estimate task complexity from text heuristics (0.0-1.0)."""
        text_lower = text.lower()
        score = 0.0
        # Length factor
        words = len(text.split())
        score += min(0.3, words / 200)
        # Complex keywords
        complex_keywords = [
            "analyze", "refactor", "debug", "architect", "design", "optimize",
            "security", "deploy", "migrate", "test", "review", "integrate",
            "scale", "distributed", "async", "concurrent", "database",
        ]
        for kw in complex_keywords:
            if kw in text_lower:
                score += 0.05
        # Code indicators
        if "```" in text or "def " in text or "class " in text:
            score += 0.15
        # Multi-step indicators
        if re.search(r'\d+\.\s', text) or "step" in text_lower:
            score += 0.1
        return min(1.0, score)

    def _find_similar_runs(self, text: str, limit: int = 20) -> list[dict[str, Any]]:
        """Find historically similar runs by token overlap."""
        text_tokens = set(re.findall(r'[a-zA-Z0-9_]+', text.lower()))
        if not text_tokens:
            return []
        scored: list[tuple[float, dict[str, Any]]] = []
        for run in self._history:
            run_tokens = set(re.findall(r'[a-zA-Z0-9_]+', (run.get("user_input", "") or "").lower()))
            if not run_tokens:
                continue
            overlap = len(text_tokens & run_tokens) / len(text_tokens | run_tokens)
            if overlap > 0.2:
                scored.append((overlap, run))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [r for _, r in scored[:limit]]

    def _get_cost_per_1k(self, complexity: float) -> float:
        """Estimate cost per 1k tokens based on complexity."""
        if complexity < 0.3:
            return 0.0002  # free/cheap providers
        elif complexity < 0.6:
            return 0.003   # mid-tier
        else:
            return 0.015   # premium

    def _recommend_provider(self, mode: str) -> str:
        """Recommend provider based on bench data and mode."""
        if not self._bench_data:
            if mode == "procedural":
                return "none"
            elif mode == "hybrid":
                return "free"
            return "premium"
        # Find best value provider from bench
        best = None
        for b in self._bench_data:
            if best is None or (b.get("success_rate", 0) > best.get("success_rate", 0)):
                best = b
        return best.get("provider", "free") if best else "free"

    def refresh(self) -> None:
        """Reload historical data."""
        self._history.clear()
        self._bench_data.clear()
        self._load_history()
        self._load_bench()
