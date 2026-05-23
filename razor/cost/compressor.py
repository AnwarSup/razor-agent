"""Context compression primitives for RazorCut Engine."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from razor.tokens import count_tokens


@dataclass
class CompressionResult:
    original_text: str
    compressed_text: str
    raw_tokens: int
    compressed_tokens: int
    strategy: str
    retained_sections: list[str] = field(default_factory=list)
    dropped_sections: list[str] = field(default_factory=list)


class ContextCompressor:
    """Provider-agnostic context surgery: remove waste, preserve decision-critical data."""

    NOISE_PATTERNS = [
        re.compile(r"^\s*$"),
        re.compile(r"^\s*(debug|trace|info):\s*$", re.I),
        re.compile(r"^\s*[-=]{5,}\s*$"),
    ]

    IMPORTANT_PATTERNS = [
        re.compile(r"error|exception|traceback|failed|denied|timeout|syntaxerror|permission", re.I),
        re.compile(r"file|path|line|contract|address|tx|provider|model|budget|token|cost", re.I),
        re.compile(r"must|wajib|jangan|always|never|constraint|requirement", re.I),
    ]

    def compress(self, text: str, max_tokens: int = 1600, task_hint: str = "") -> CompressionResult:
        normalized = "\n".join(line.rstrip() for line in text.strip().splitlines())
        raw_tokens = self.estimate_tokens(normalized)
        lines = self._dedupe_lines(normalized.splitlines())
        deduped = "\n".join(line for line in lines if not self._is_noise(line))
        deduped_tokens = self.estimate_tokens(deduped)
        if deduped_tokens <= max_tokens:
            return CompressionResult(
                original_text=text,
                compressed_text=deduped,
                raw_tokens=raw_tokens,
                compressed_tokens=deduped_tokens,
                strategy="dedupe_under_budget" if deduped_tokens < raw_tokens else "passthrough_under_budget",
                retained_sections=["deduped_all"],
                dropped_sections=["duplicates", "blank_lines"] if deduped_tokens < raw_tokens else [],
            )

        important = [line for line in lines if self._is_important(line)]
        context = [line for line in lines if line not in important and not self._is_noise(line)]

        budget_chars = max_tokens * 4
        head = "\n".join(context[:40])
        critical = "\n".join(important[:160])
        tail = "\n".join(context[-30:])
        compressed = (
            f"[TASK_HINT]\n{task_hint}\n\n"
            f"[CRITICAL_FACTS_AND_ERRORS]\n{critical}\n\n"
            f"[CONTEXT_HEAD]\n{head}\n\n"
            f"[CONTEXT_TAIL]\n{tail}"
        ).strip()

        if len(compressed) > budget_chars:
            compressed = compressed[:budget_chars] + "\n[TRUNCATED_BY_RAZORCUT]"

        compressed_tokens = min(max_tokens, self.estimate_tokens(compressed))
        return CompressionResult(
            original_text=text,
            compressed_text=compressed,
            raw_tokens=raw_tokens,
            compressed_tokens=compressed_tokens,
            strategy="context_surgery",
            retained_sections=["critical", "head", "tail", "task_hint"],
            dropped_sections=["duplicates", "blank_lines", "low_signal_middle"],
        )

    def estimate_tokens(self, text: str) -> int:
        if not text:
            return 0
        return max(1, count_tokens(text))

    def _dedupe_lines(self, lines: list[str]) -> list[str]:
        seen: set[str] = set()
        output: list[str] = []
        for line in lines:
            key = line.strip()
            if key and key in seen:
                continue
            seen.add(key)
            output.append(line)
        return output

    def _is_noise(self, line: str) -> bool:
        return any(pattern.search(line) for pattern in self.NOISE_PATTERNS)

    def _is_important(self, line: str) -> bool:
        return any(pattern.search(line) for pattern in self.IMPORTANT_PATTERNS)
