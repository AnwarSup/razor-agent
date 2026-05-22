"""Input sanitization guard for Razor Agent."""

from __future__ import annotations

import re
from dataclasses import dataclass


# Patterns that indicate potentially dangerous input
_DANGEROUS_PATTERNS = [
    re.compile(r"rm\s+-rf\s+/", re.IGNORECASE),          # rm -rf /
    re.compile(r":\(\)\s*\{.*\}:", re.IGNORECASE),        # fork bomb
    re.compile(r"curl\s+.*\|\s*(ba)?sh", re.IGNORECASE),  # curl pipe to shell
    re.compile(r"wget\s+.*\|\s*(ba)?sh", re.IGNORECASE),  # wget pipe to shell
    re.compile(r"<\s*/dev/sd[a-z]", re.IGNORECASE),       # disk write
    re.compile(r"mkfs\.", re.IGNORECASE),                  # format disk
    re.compile(r"dd\s+if=.*of=/dev/", re.IGNORECASE),      # dd to device
    re.compile(r">\s*/etc/", re.IGNORECASE),               # write to /etc
    re.compile(r"chmod\s+777\s+/", re.IGNORECASE),        # chmod 777 /
]


@dataclass
class SanitizeResult:
    """Result of input sanitization check."""
    clean: bool
    blocked_pattern: str | None = None
    original_length: int = 0


class InputSanitizer:
    """Strips dangerous shell-injection patterns from user prompts.

    Usage:
        sanitizer = InputSanitizer()
        result = sanitizer.check(user_input)
        if not result.clean:
            raise ValueError(f"Blocked dangerous pattern: {result.blocked_pattern}")
    """

    def check(self, text: str) -> SanitizeResult:
        """Check text for dangerous patterns. Returns clean=True if safe."""
        for pattern in _DANGEROUS_PATTERNS:
            if pattern.search(text):
                return SanitizeResult(
                    clean=False,
                    blocked_pattern=pattern.pattern,
                    original_length=len(text),
                )
        return SanitizeResult(clean=True, original_length=len(text))

    def sanitize(self, text: str) -> str:
        """Remove dangerous patterns and return cleaned text."""
        result = text
        for pattern in _DANGEROUS_PATTERNS:
            result = pattern.sub("[BLOCKED]", result)
        return result


# Global instance
_sanitizer = InputSanitizer()


def get_sanitizer() -> InputSanitizer:
    """Get the global input sanitizer instance."""
    return _sanitizer
