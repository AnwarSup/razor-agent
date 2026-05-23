"""Shared token counting utility with tiktoken support and fallback."""

from __future__ import annotations

# Try to import tiktoken for accurate token counting
try:
    import tiktoken as _tiktoken
    _TIKTOKEN_AVAILABLE = True
    try:
        _ENCODING = _tiktoken.encoding_for_model("gpt-4o")
    except Exception:
        _ENCODING = _tiktoken.get_encoding("cl100k_base")
except ImportError:
    _tiktoken = None  # type: ignore[assignment]
    _TIKTOKEN_AVAILABLE = False
    _ENCODING = None  # type: ignore[assignment]


def count_tokens(text: str) -> int:
    """Count tokens using tiktoken when available, else len//4 fallback."""
    if not text:
        return 0
    if _TIKTOKEN_AVAILABLE and _ENCODING is not None:
        return len(_ENCODING.encode(text))
    return max(1, len(text) // 4)


def is_tiktoken_available() -> bool:
    """Check whether tiktoken is available."""
    return _TIKTOKEN_AVAILABLE
