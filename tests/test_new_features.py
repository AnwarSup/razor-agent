"""Tests for new features: Gemini, Cohere providers, ProviderReliability, trigram cache, reliability integration."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from razor.providers.reliability import ProviderReliability


# ============================================================
# ProviderReliability
# ============================================================

class TestProviderReliability:
    def test_record_success(self):
        rel = ProviderReliability()
        rel.record("openai", success=True, latency_ms=150)
        stats = rel.get_stats("openai")
        assert stats["total_calls"] == 1
        assert stats["known"] is True
        assert stats["consecutive_failures"] == 0
        assert stats["avg_latency_ms"] == 150

    def test_record_failure(self):
        rel = ProviderReliability()
        rel.record("openai", success=False, latency_ms=0)
        stats = rel.get_stats("openai")
        assert stats["total_calls"] == 1
        assert stats["consecutive_failures"] == 1

    def test_consecutive_failures_build_up(self):
        rel = ProviderReliability()
        for _ in range(3):
            rel.record("openai", success=False)
        stats = rel.get_stats("openai")
        assert stats["consecutive_failures"] == 3

    def test_consecutive_failures_reset_on_success(self):
        rel = ProviderReliability()
        rel.record("openai", success=False)
        rel.record("openai", success=False)
        rel.record("openai", success=True)
        stats = rel.get_stats("openai")
        assert stats["consecutive_failures"] == 0

    def test_score_decays_with_time(self):
        rel = ProviderReliability(decay_half_life=0.1)
        rel.record("openai", success=False)
        s1 = rel.score("openai")
        time.sleep(0.15)
        s2 = rel.score("openai")
        assert s2 > s1  # score improves as failure decays

    def test_score_perfect_success(self):
        rel = ProviderReliability()
        for _ in range(10):
            rel.record("openai", success=True, latency_ms=100)
        score = rel.score("openai")
        assert score > 0.9

    def test_score_unknown_provider(self):
        rel = ProviderReliability()
        assert rel.score("unknown") == 0.8  # slightly optimistic default

    def test_sort_by_reliability(self):
        rel = ProviderReliability()
        for _ in range(5):
            rel.record("bad", success=False)
        rel.record("good", success=True, latency_ms=100)

        # Create mock provider objects
        class FakeProv:
            def __init__(self, n):
                self.name = n
                self.intelligence_score = 0.5

        sorted_p = rel.sort_by_reliability([FakeProv("bad"), FakeProv("good"), FakeProv("neutral")])
        assert sorted_p[0].name == "good"
        assert sorted_p[-1].name == "bad"

    def test_get_stats_unknown_provider(self):
        rel = ProviderReliability()
        stats = rel.get_stats("brand_new")
        assert stats["known"] is False
        assert stats["provider"] == "brand_new"

    def test_avg_latency_calculation(self):
        rel = ProviderReliability()
        rel.record("p", success=True, latency_ms=100)
        rel.record("p", success=True, latency_ms=200)
        rel.record("p", success=True, latency_ms=300)
        stats = rel.get_stats("p")
        assert stats["avg_latency_ms"] == 200

    def test_get_all_stats(self):
        rel = ProviderReliability()
        rel.record("a", success=True)
        rel.record("b", success=False)
        all_stats = rel.get_all_stats()
        assert "a" in all_stats
        assert "b" in all_stats

    def test_reset(self):
        rel = ProviderReliability()
        rel.record("p", success=True)
        rel.reset("p")
        stats = rel.get_stats("p")
        assert stats["known"] is False


# ============================================================
# RazorCache trigram cosine
# ============================================================

class TestTrigramCache:
    def test_trigram_fuzzy_hit(self, tmp_path):
        from razor.runtime.cache import RazorCache
        cache = RazorCache(db_path=tmp_path / "cache.db", ttl_seconds=3600)
        sig = RazorCache.make_signature("prov", "m", "agentic")
        cache.put(sig, "What is the capital of France?", "Paris", "prov", "m", 0.01, 20, tenant_id="t1")
        # Similar query — should match via trigram cosine
        hit = cache.lookup(sig, "What is the capital of France", tenant_id="t1")
        assert hit is not None
        assert hit.score > 0.85

    def test_trigram_no_match_dissimilar(self, tmp_path):
        from razor.runtime.cache import RazorCache
        cache = RazorCache(db_path=tmp_path / "cache.db", ttl_seconds=3600)
        sig = RazorCache.make_signature("prov", "m", "agentic")
        cache.put(sig, "What is the capital of France?", "Paris", "prov", "m", 0.01, 20, tenant_id="t1")
        hit = cache.lookup(sig, "Calculate the derivative of x^2", tenant_id="t1")
        assert hit is None

    def test_trigram_function(self):
        from razor.runtime.cache import RazorCache
        trigrams = RazorCache._trigrams("hello")
        assert "hel" in trigrams
        assert "ell" in trigrams
        assert "llo" in trigrams


# ============================================================
# Gemini + Cohere providers (init + properties)
# ============================================================

class TestGeminiProvider:
    def test_gemini_init_requires_api_key(self):
        from razor.providers.llm.gemini import GeminiProvider
        p = GeminiProvider(api_key="", model="gemini-2.0-flash")
        with pytest.raises(RuntimeError, match="no API key"):
            p.call(prompt="test")

    def test_gemini_init_success(self):
        from razor.providers.llm.gemini import GeminiProvider
        p = GeminiProvider(api_key="test-key", model="gemini-2.0-flash")
        assert p.name == "gemini"
        assert p.model == "gemini-2.0-flash"
        assert p.cost_per_1k_tokens_usd > 0

    def test_gemini_free_model(self):
        from razor.providers.llm.gemini import GeminiProvider
        p = GeminiProvider(api_key="test-key", model="gemini-2.0-flash", is_free=True)
        assert p.cost_per_1k_tokens_usd == 0.0


class TestCohereProvider:
    def test_cohere_init_requires_api_key(self):
        from razor.providers.llm.cohere import CohereProvider
        p = CohereProvider(api_key="", model="command-r")
        with pytest.raises(RuntimeError, match="no API key"):
            p.call(prompt="test")

    def test_cohere_init_success(self):
        from razor.providers.llm.cohere import CohereProvider
        p = CohereProvider(api_key="test-key", model="command-r-plus")
        assert p.name == "cohere"
        assert p.model == "command-r-plus"
        assert p.cost_per_1k_tokens_usd > 0

    def test_cohere_free_model(self):
        from razor.providers.llm.cohere import CohereProvider
        p = CohereProvider(api_key="test-key", model="command-r", is_free=True)
        assert p.cost_per_1k_tokens_usd == 0.0


# ============================================================
# RazorRoute + reliability integration
# ============================================================

class TestRazorRouteReliability:
    def test_route_accepts_reliability_param(self):
        from razor.runtime.route import RazorRoute
        registry = MagicMock()
        rel = ProviderReliability()
        route = RazorRoute(registry, reliability=rel)
        assert route.reliability is rel

    def test_route_works_without_reliability(self):
        from razor.runtime.route import RazorRoute
        registry = MagicMock()
        route = RazorRoute(registry)
        assert route.reliability is None

    def test_reliability_records_outcomes(self):
        rel = ProviderReliability()
        rel.record("test_provider", success=True, latency_ms=100)
        rel.record("test_provider", success=False, latency_ms=0)
        stats = rel.get_stats("test_provider")
        assert stats["total_calls"] == 2
        assert stats["consecutive_failures"] == 1
