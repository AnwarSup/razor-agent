"""RazorDelta — task delta extraction and reuse hints."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from razor.tokens import count_tokens

# Stopwords for keyword extraction
_STOPWORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "need", "dare", "ought",
    "used", "to", "of", "in", "for", "on", "with", "at", "by", "from",
    "as", "into", "through", "during", "before", "after", "above", "below",
    "between", "out", "off", "over", "under", "again", "further", "then",
    "once", "here", "there", "when", "where", "why", "how", "all", "both",
    "each", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "just",
    "and", "but", "or", "if", "while", "this", "that", "these", "those",
    "it", "its", "i", "me", "my", "we", "our", "you", "your", "he", "him",
    "his", "she", "her", "they", "them", "their", "about", "which", "what",
    "who", "whom", "up",
})


@dataclass
class DeltaResult:
    similarity: float
    changed_tokens_estimate: int
    reusable_tokens_estimate: int
    reused_trace_ids: list[str] = field(default_factory=list)
    delta_summary: str = ""


class RazorDelta:
    """Detect task-level deltas against recent successful traces."""

    def __init__(self, episodic_store):
        self.episodic = episodic_store

    def compare(self, user_input: str, limit: int = 3) -> DeltaResult:
        traces = self.episodic.find_similar(user_input, limit=limit)
        if not traces:
            raw_tokens = count_tokens(user_input)
            return DeltaResult(
                similarity=0.0,
                changed_tokens_estimate=raw_tokens,
                reusable_tokens_estimate=0,
                delta_summary="No prior trace found",
            )

        best = traces[0]
        similarity = self._similarity(user_input, best.get("user_input", ""))
        raw_tokens = count_tokens(user_input)
        reusable = int(raw_tokens * similarity)
        changed = max(1, raw_tokens - reusable)
        summary = self._summary(user_input, best, similarity)
        return DeltaResult(
            similarity=similarity,
            changed_tokens_estimate=changed,
            reusable_tokens_estimate=reusable,
            reused_trace_ids=[t["trace_id"] for t in traces],
            delta_summary=summary,
        )

    def _similarity(self, a: str, b: str) -> float:
        """Semantic similarity using word/n-gram/keyword overlap with SequenceMatcher fallback."""
        try:
            a_lower = a.lower().strip()
            b_lower = b.lower().strip()

            if not a_lower and not b_lower:
                return 0.0
            if a_lower == b_lower:
                return 1.0

            a_words = a_lower.split()
            b_words = b_lower.split()

            if not a_words or not b_words:
                return SequenceMatcher(None, a_lower, b_lower).ratio()

            # Word-level Jaccard similarity
            a_set = set(a_words)
            b_set = set(b_words)
            jaccard_words = len(a_set & b_set) / max(1, len(a_set | b_set))

            # N-gram overlap (bigrams + trigrams combined)
            ngram_overlap = self._ngram_overlap(a_words, b_words)

            # Keyword overlap
            keyword_overlap = self._keyword_overlap(a_words, b_words)

            return 0.4 * jaccard_words + 0.3 * ngram_overlap + 0.3 * keyword_overlap
        except Exception:
            return SequenceMatcher(None, a.lower(), b.lower()).ratio()

    def _ngram_overlap(self, a_words: list[str], b_words: list[str]) -> float:
        """Compute bigram + trigram Jaccard overlap."""
        a_bigrams = set(zip(a_words, a_words[1:]))
        b_bigrams = set(zip(b_words, b_words[1:]))
        a_trigrams = set(zip(a_words, a_words[1:], a_words[2:]))
        b_trigrams = set(zip(b_words, b_words[1:], b_words[2:]))

        bigram_union = a_bigrams | b_bigrams
        bigram_score = len(a_bigrams & b_bigrams) / max(1, len(bigram_union)) if bigram_union else 0.0

        trigram_union = a_trigrams | b_trigrams
        trigram_score = len(a_trigrams & b_trigrams) / max(1, len(trigram_union)) if trigram_union else 0.0

        # Weight bigrams more since they're more common
        return 0.6 * bigram_score + 0.4 * trigram_score

    def _keyword_overlap(self, a_words: list[str], b_words: list[str]) -> float:
        """Compute keyword overlap excluding stopwords and short words."""
        a_kw = {w for w in a_words if len(w) > 3 and w not in _STOPWORDS}
        b_kw = {w for w in b_words if len(w) > 3 and w not in _STOPWORDS}

        if not a_kw and not b_kw:
            return 0.0
        if not a_kw or not b_kw:
            return 0.0

        return len(a_kw & b_kw) / max(1, len(a_kw | b_kw))

    def _summary(self, current: str, trace: dict[str, Any], similarity: float) -> str:
        baseline = trace.get("user_input", "")
        return (
            f"similarity={similarity:.2f}; baseline='{baseline[:80]}'; "
            f"current='{current[:80]}'; result={trace.get('result_status')}"
        )
