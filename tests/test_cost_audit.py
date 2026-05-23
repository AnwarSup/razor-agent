"""Tests for razor.cost.audit — SavingsReport."""

from __future__ import annotations

import pytest
from razor.cost.audit import SavingsReport


class TestSavingsReport:
    """SavingsReport.from_tokens() + to_dict() tests."""

    def test_basic_calculation(self):
        r = SavingsReport.from_tokens(
            raw_tokens=1000, compressed_tokens=600,
            cost_per_1k_tokens_usd=0.01, strategy="dedupe"
        )
        assert r.raw_tokens == 1000
        assert r.compressed_tokens == 600
        assert r.saved_tokens == 400
        assert r.raw_cost_usd == pytest.approx(0.01)
        assert r.compressed_cost_usd == pytest.approx(0.006)
        assert r.saved_cost_usd == pytest.approx(0.004)
        assert r.compression_ratio == pytest.approx(0.6)
        assert r.strategy == "dedupe"

    def test_zero_cost_provider(self):
        r = SavingsReport.from_tokens(
            raw_tokens=500, compressed_tokens=200,
            cost_per_1k_tokens_usd=0.0, strategy="free"
        )
        assert r.raw_cost_usd == 0.0
        assert r.compressed_cost_usd == 0.0
        assert r.saved_cost_usd == 0.0
        assert r.compression_ratio == pytest.approx(0.4)

    def test_zero_raw_tokens(self):
        r = SavingsReport.from_tokens(
            raw_tokens=0, compressed_tokens=0,
            cost_per_1k_tokens_usd=0.01, strategy="empty"
        )
        assert r.saved_tokens == 0
        assert r.compression_ratio == 1.0  # division by zero guard

    def test_compressed_exceeds_raw_clamped(self):
        r = SavingsReport.from_tokens(
            raw_tokens=100, compressed_tokens=200,
            cost_per_1k_tokens_usd=0.01, strategy="expand"
        )
        assert r.saved_tokens == 0  # max(0, 100-200)
        assert r.saved_cost_usd == 0.0  # max(0.0, ...)

    def test_negative_tokens_clamped(self):
        r = SavingsReport.from_tokens(
            raw_tokens=-10, compressed_tokens=-5,
            cost_per_1k_tokens_usd=0.01, strategy="bug"
        )
        assert r.raw_tokens == 0
        assert r.compressed_tokens == 0
        assert r.saved_tokens == 0

    def test_perfect_compression(self):
        r = SavingsReport.from_tokens(
            raw_tokens=1000, compressed_tokens=100,
            cost_per_1k_tokens_usd=0.02, strategy="extreme"
        )
        assert r.compression_ratio == pytest.approx(0.1)
        assert r.saved_tokens == 900
        assert r.saved_cost_usd == pytest.approx(0.018)

    def test_to_dict(self):
        r = SavingsReport.from_tokens(
            raw_tokens=100, compressed_tokens=50,
            cost_per_1k_tokens_usd=0.01, strategy="test"
        )
        d = r.to_dict()
        assert isinstance(d, dict)
        assert d["raw_tokens"] == 100
        assert d["compressed_tokens"] == 50
        assert d["strategy"] == "test"
        assert "saved_tokens" in d
        assert "compression_ratio" in d
