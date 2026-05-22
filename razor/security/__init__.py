"""Razor security utilities — rate limiting and input sanitization."""

from __future__ import annotations

import re
import time
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class _Bucket:
    """Token bucket for rate limiting."""
    tokens: float
    last_refill: float = field(default_factory=time.monotonic)


class RateLimiter:
    """Per-tenant in-memory token bucket rate limiter.

    Usage:
        limiter = RateLimiter(max_tokens=60, refill_rate=1.0)  # 60 req/min
        if limiter.allow("tenant_id"):
            process_request()
        else:
            raise HTTPException(429)
    """

    def __init__(self, max_tokens: int = 60, refill_rate: float = 1.0):
        self._max_tokens = max_tokens
        self._refill_rate = refill_rate  # tokens per second
        self._buckets: dict[str, _Bucket] = defaultdict(
            lambda: _Bucket(tokens=float(max_tokens))
        )

    def allow(self, tenant_id: str) -> bool:
        """Check if request is allowed for this tenant."""
        bucket = self._buckets[tenant_id]
        now = time.monotonic()
        elapsed = now - bucket.last_refill
        bucket.tokens = min(self._max_tokens, bucket.tokens + elapsed * self._refill_rate)
        bucket.last_refill = now
        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return True
        return False

    def reset(self, tenant_id: str) -> None:
        """Reset rate limit for a tenant."""
        self._buckets.pop(tenant_id, None)


# Global rate limiter instance (60 requests per minute per tenant)
_global_limiter = RateLimiter(max_tokens=60, refill_rate=1.0)


def get_limiter() -> RateLimiter:
    """Get the global rate limiter instance."""
    return _global_limiter
