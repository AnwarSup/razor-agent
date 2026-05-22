"""Provider reliability tracking — health scoring for smart failover.

Tracks success rate, latency, and recent failures per provider.
Returns a reliability score (0.0-1.0) that RazorRoute uses to weight failover order.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProviderStats:
    """Per-provider reliability statistics."""

    provider: str
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    total_latency_ms: int = 0
    recent_failures: list[float] = field(default_factory=list)  # timestamps of last 10 failures
    last_success_at: float = 0.0
    last_failure_at: float = 0.0
    consecutive_failures: int = 0

    @property
    def success_rate(self) -> float:
        if self.total_calls == 0:
            return 1.0  # unknown = optimistic
        return self.successful_calls / self.total_calls

    @property
    def avg_latency_ms(self) -> int:
        if self.successful_calls == 0:
            return 9999
        return self.total_latency_ms // self.successful_calls

    @property
    def failure_window_count(self) -> int:
        """Failures in the last 5 minutes."""
        cutoff = time.time() - 300
        return sum(1 for ts in self.recent_failures if ts >= cutoff)


class ProviderReliability:
    """Track and score provider reliability for smart failover.

    Usage:
        rel = ProviderReliability()
        rel.record("openai", success=True, latency_ms=1200)
        rel.record("anthropic", success=False, latency_ms=0)
        score = rel.score("openai")  # 0.0-1.0
        sorted_providers = rel.sort_by_reliability(provider_list)
    """

    def __init__(self, window_minutes: int = 30, decay_half_life: float = 600.0):
        self._stats: dict[str, ProviderStats] = {}
        self._window_minutes = window_minutes
        self._decay_half_life = decay_half_life

    def record(
        self,
        provider: str,
        success: bool,
        latency_ms: int = 0,
        error: str | None = None,
    ) -> None:
        """Record a provider call outcome."""
        stats = self._stats.get(provider)
        if stats is None:
            stats = ProviderStats(provider=provider)
            self._stats[provider] = stats

        stats.total_calls += 1
        now = time.time()

        if success:
            stats.successful_calls += 1
            stats.total_latency_ms += latency_ms
            stats.last_success_at = now
            stats.consecutive_failures = 0
        else:
            stats.failed_calls += 1
            stats.last_failure_at = now
            stats.consecutive_failures += 1
            stats.recent_failures.append(now)
            # Keep only last 10 failures
            if len(stats.recent_failures) > 10:
                stats.recent_failures = stats.recent_failures[-10:]

    def score(self, provider: str) -> float:
        """Get reliability score (0.0-1.0) for a provider.

        Factors:
          - Historical success rate (60% weight)
          - Recent failure recency (25% weight)
          - Consecutive failure penalty (15% weight)
        """
        stats = self._stats.get(provider)
        if stats is None:
            return 0.8  # unknown = slightly optimistic

        # Factor 1: success rate (0.0-1.0)
        sr = stats.success_rate

        # Factor 2: recent failure decay (1.0 = no recent failures, 0.0 = many recent)
        now = time.time()
        recent_penalty = 0.0
        for fail_ts in stats.recent_failures:
            age = now - fail_ts
            if age < self._window_minutes * 60:
                # Exponential decay: more recent = heavier penalty
                decay = 2 ** (-age / self._decay_half_life)
                recent_penalty += decay
        recent_factor = max(0.0, 1.0 - min(recent_penalty / 3.0, 1.0))

        # Factor 3: consecutive failure penalty
        consec_penalty = max(0.0, 1.0 - stats.consecutive_failures * 0.2)

        # Weighted combination
        score = (sr * 0.60) + (recent_factor * 0.25) + (consec_penalty * 0.15)
        return round(min(max(score, 0.0), 1.0), 4)

    def sort_by_reliability(
        self, providers: list[Any], score_attr: str = "intelligence_score"
    ) -> list[Any]:
        """Sort providers by reliability score (descending), then by existing quality.

        Providers with no stats get a default score of 0.8 (slightly optimistic).
        """
        def sort_key(p):
            rel_score = self.score(p.name)
            quality = getattr(p, score_attr, 0.5)
            # Composite: 70% reliability + 30% quality
            return -(rel_score * 0.7 + quality * 0.3)

        return sorted(providers, key=sort_key)

    def get_stats(self, provider: str) -> dict[str, Any]:
        """Get raw stats for a provider."""
        stats = self._stats.get(provider)
        if stats is None:
            return {"provider": provider, "known": False}
        return {
            "provider": provider,
            "known": True,
            "total_calls": stats.total_calls,
            "success_rate": round(stats.success_rate, 4),
            "avg_latency_ms": stats.avg_latency_ms,
            "consecutive_failures": stats.consecutive_failures,
            "recent_failures_5m": stats.failure_window_count,
            "reliability_score": self.score(provider),
        }

    def get_all_stats(self) -> dict[str, dict[str, Any]]:
        """Get stats for all tracked providers."""
        return {name: self.get_stats(name) for name in self._stats}

    def reset(self, provider: str | None = None) -> None:
        """Reset stats for a provider or all providers."""
        if provider:
            self._stats.pop(provider, None)
        else:
            self._stats.clear()
