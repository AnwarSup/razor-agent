"""Tests for Phase 2b: semantic similarity delta and token counting upgrades."""

from __future__ import annotations

from unittest.mock import patch

from razor.memory.delta import DeltaResult, RazorDelta
from razor.tokens import count_tokens, is_tiktoken_available
from razor.cost.compressor import ContextCompressor


# ── Helpers ──────────────────────────────────────────────────────────────────

class FakeEpisodicStore:
    """Minimal episodic store stub for delta tests."""
    def __init__(self, traces=None):
        self._traces = traces or []

    def find_similar(self, user_input: str, limit: int = 5) -> list[dict]:
        return self._traces[:limit]


# ═════════════════════════════════════════════════════════════════════════════
# 1. Semantic Similarity — _similarity
# ═════════════════════════════════════════════════════════════════════════════

class TestSemanticSimilarity:
    def test_identical_inputs_high_similarity(self):
        """Identical strings should yield similarity close to 1.0."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity("deploy the application", "deploy the application")
        assert s > 0.9

    def test_semantically_similar_different_wording(self):
        """Different wording about same topic should have moderate-high similarity."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity(
            "deploy the application to production server",
            "deploy the app to production environment",
        )
        assert s > 0.3, f"Expected > 0.3 for semantically similar, got {s}"

    def test_completely_unrelated_inputs(self):
        """Completely unrelated inputs should have very low similarity."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity(
            "quantum entanglement physics experiment",
            "bake chocolate chip cookies recipe",
        )
        assert s < 0.15, f"Expected < 0.15 for unrelated, got {s}"

    def test_partial_overlap_moderate_similarity(self):
        """Partially overlapping inputs should yield moderate similarity."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity(
            "deploy the application to production",
            "deploy the application to staging",
        )
        assert 0.3 < s < 0.95, f"Expected 0.3-0.95 for partial overlap, got {s}"

    def test_empty_strings(self):
        """Empty strings should return 0 similarity."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity("", "")
        assert s == 0.0

    def test_one_empty_string(self):
        """One empty string should return low similarity."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity("hello world", "")
        assert s < 0.2

    def test_case_insensitive(self):
        """Similarity should be case-insensitive."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity("Hello World", "hello world")
        assert s > 0.9

    def test_single_word_match(self):
        """Single identical word should return high similarity."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity("test", "test")
        assert s > 0.9

    def test_return_value_is_float(self):
        """_similarity always returns a float."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity("abc", "xyz")
        assert isinstance(s, float)

    def test_similarity_in_range_0_to_1(self):
        """Similarity should always be between 0 and 1."""
        delta = RazorDelta(FakeEpisodicStore())
        for a, b in [
            ("hello", "world"),
            ("same", "same"),
            ("", "nonempty"),
            ("a b c d e", "f g h i j"),
        ]:
            s = delta._similarity(a, b)
            assert 0.0 <= s <= 1.0, f"Similarity {s} out of range for ({a!r}, {b!r})"

    def test_ngram_overlap_detection(self):
        """Bigram/trigram overlap should boost similarity for phrase matches."""
        delta = RazorDelta(FakeEpisodicStore())
        # "to production" appears in both as a bigram
        s = delta._similarity(
            "deploy application to production now",
            "send application to production please",
        )
        assert s > 0.2, f"Expected ngram overlap boost, got {s}"


# ═════════════════════════════════════════════════════════════════════════════
# 2. Token Counting — _count_tokens / count_tokens
# ═════════════════════════════════════════════════════════════════════════════

class TestTokenCounting:
    def test_count_tokens_empty_string(self):
        """Empty string returns 0 tokens."""
        assert count_tokens("") == 0

    def test_count_tokens_positive_for_text(self):
        """Non-empty text returns positive token count."""
        result = count_tokens("Hello, world!")
        assert result > 0

    def test_count_tokens_longer_text_more_tokens(self):
        """Longer text should produce more tokens than shorter text."""
        short = count_tokens("hi")
        long = count_tokens("This is a much longer sentence with many more words in it.")
        assert long > short

    def test_count_tokens_returns_int(self):
        """count_tokens returns an integer."""
        result = count_tokens("test string")
        assert isinstance(result, int)

    def test_count_tokens_reasonable_range(self):
        """Token count should be in a reasonable range for known text."""
        text = "The quick brown fox jumps over the lazy dog"
        count = count_tokens(text)
        # This 9-word sentence should be roughly 9-15 tokens
        assert 5 <= count <= 25, f"Unexpected token count {count} for: {text}"

    def test_count_tokens_consistency(self):
        """count_tokens should return the same value on repeated calls."""
        text = "consistency test text"
        c1 = count_tokens(text)
        c2 = count_tokens(text)
        assert c1 == c2

    @patch("razor.tokens._TIKTOKEN_AVAILABLE", False)
    def test_count_tokens_fallback_no_tiktoken(self):
        """When tiktoken unavailable, falls back to len//4."""
        from razor.tokens import count_tokens as ct
        text = "A" * 100  # 100 chars
        result = ct(text)
        assert result == 25  # 100 // 4

    def test_is_tiktoken_available_returns_bool(self):
        """is_tiktoken_available returns a boolean."""
        result = is_tiktoken_available()
        assert isinstance(result, bool)

    def test_tiktoken_is_actually_available(self):
        """tiktoken should be installed and available."""
        assert is_tiktoken_available() is True


# ═════════════════════════════════════════════════════════════════════════════
# 3. RazorDelta.compare() — DeltaResult structure
# ═════════════════════════════════════════════════════════════════════════════

class TestRazorDeltaCompare:
    def test_no_traces_returns_delta_result(self):
        """No traces returns DeltaResult with correct structure."""
        delta = RazorDelta(FakeEpisodicStore(traces=[]))
        result = delta.compare("test input")
        assert isinstance(result, DeltaResult)
        assert result.similarity == 0.0
        assert result.reusable_tokens_estimate == 0
        assert result.delta_summary == "No prior trace found"
        assert result.changed_tokens_estimate > 0

    def test_with_traces_returns_correct_structure(self):
        """With traces, returns DeltaResult with all fields populated."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "deploy the app", "result_status": "ok"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("deploy the application")
        assert isinstance(result, DeltaResult)
        assert isinstance(result.similarity, float)
        assert isinstance(result.changed_tokens_estimate, int)
        assert isinstance(result.reusable_tokens_estimate, int)
        assert isinstance(result.reused_trace_ids, list)
        assert isinstance(result.delta_summary, str)
        assert "tr-1" in result.reused_trace_ids

    def test_compare_signature_unchanged(self):
        """compare() accepts user_input and limit parameters."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "test", "result_status": "ok"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("test", limit=5)
        assert isinstance(result, DeltaResult)

    def test_changed_plus_reusable_equals_raw(self):
        """changed + reusable should equal raw tokens (approximately)."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "deploy the app", "result_status": "ok"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("deploy the app")
        raw = count_tokens("deploy the app")
        # Due to int rounding, they may differ by at most 1
        assert abs(result.changed_tokens_estimate + result.reusable_tokens_estimate - raw) <= 1

    def test_multiple_traces_all_ids_returned(self):
        """All trace IDs should be in reused_trace_ids."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "test input", "result_status": "ok"},
            {"trace_id": "tr-2", "user_input": "test input here", "result_status": "ok"},
            {"trace_id": "tr-3", "user_input": "test input now", "result_status": "ok"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("test input", limit=3)
        assert "tr-1" in result.reused_trace_ids
        assert "tr-2" in result.reused_trace_ids
        assert "tr-3" in result.reused_trace_ids

    def test_token_counting_used_in_compare(self):
        """compare() should use count_tokens, not old word-split method."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "hello", "result_status": "ok"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("hello")
        raw = count_tokens("hello")
        # changed is always >= 1 due to max(1, ...) guard
        assert result.changed_tokens_estimate >= 1
        assert result.reusable_tokens_estimate >= 0
        # reusable should match raw (similarity is 1.0 for identical input)
        assert result.reusable_tokens_estimate == raw


# ═════════════════════════════════════════════════════════════════════════════
# 4. Compressor estimate_tokens upgrade
# ═════════════════════════════════════════════════════════════════════════════

class TestCompressorTokenUpgrade:
    def test_estimate_tokens_uses_shared_utility(self):
        """Compressor.estimate_tokens should use the shared count_tokens."""
        comp = ContextCompressor()
        text = "Hello, this is a test sentence."
        result = comp.estimate_tokens(text)
        expected = count_tokens(text)
        assert result == max(1, expected)

    def test_estimate_tokens_empty(self):
        """Empty text returns 0."""
        comp = ContextCompressor()
        assert comp.estimate_tokens("") == 0

    def test_estimate_tokens_positive(self):
        """Non-empty text returns positive count."""
        comp = ContextCompressor()
        assert comp.estimate_tokens("hello world") > 0

    def test_estimate_tokens_returns_int(self):
        """estimate_tokens returns an integer."""
        comp = ContextCompressor()
        result = comp.estimate_tokens("test")
        assert isinstance(result, int)


# ═════════════════════════════════════════════════════════════════════════════
# 5. Keyword extraction
# ═════════════════════════════════════════════════════════════════════════════

class TestKeywordExtraction:
    def test_stopwords_excluded_from_keywords(self):
        """Stopwords should not be treated as keywords."""
        delta = RazorDelta(FakeEpisodicStore())
        # "the", "is", "a", "to", "of" are stopwords
        kw = delta._keyword_overlap(
            ["the", "quick", "brown", "fox"],
            ["the", "quick", "brown", "dog"],
        )
        # "quick" and "brown" are keywords (>3 chars, not stopwords)
        # "the" is a stopword, "fox"/"dog" are only 3 chars
        assert kw > 0  # "quick" and "brown" overlap

    def test_short_words_excluded(self):
        """Words with 3 or fewer characters should be excluded from keywords."""
        delta = RazorDelta(FakeEpisodicStore())
        kw = delta._keyword_overlap(
            ["abc", "def", "xyz"],
            ["abc", "def", "xyz"],
        )
        # All words are <= 3 chars, so no keywords
        assert kw == 0.0

    def test_keyword_overlap_returns_float(self):
        """_keyword_overlap should return a float."""
        delta = RazorDelta(FakeEpisodicStore())
        result = delta._keyword_overlap(["test", "word"], ["test", "word"])
        assert isinstance(result, float)
