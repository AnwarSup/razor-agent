"""Savings report for RazorCut Engine."""

from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass
class SavingsReport:
    raw_tokens: int
    compressed_tokens: int
    saved_tokens: int
    raw_cost_usd: float
    compressed_cost_usd: float
    saved_cost_usd: float
    compression_ratio: float
    strategy: str

    @classmethod
    def from_tokens(
        cls,
        raw_tokens: int,
        compressed_tokens: int,
        cost_per_1k_tokens_usd: float,
        strategy: str,
    ) -> "SavingsReport":
        raw_tokens = max(0, raw_tokens)
        compressed_tokens = max(0, compressed_tokens)
        saved_tokens = max(0, raw_tokens - compressed_tokens)
        raw_cost = raw_tokens / 1000 * cost_per_1k_tokens_usd
        compressed_cost = compressed_tokens / 1000 * cost_per_1k_tokens_usd
        ratio = compressed_tokens / raw_tokens if raw_tokens else 1.0
        return cls(
            raw_tokens=raw_tokens,
            compressed_tokens=compressed_tokens,
            saved_tokens=saved_tokens,
            raw_cost_usd=raw_cost,
            compressed_cost_usd=compressed_cost,
            saved_cost_usd=max(0.0, raw_cost - compressed_cost),
            compression_ratio=ratio,
            strategy=strategy,
        )

    def to_dict(self) -> dict:
        return asdict(self)
