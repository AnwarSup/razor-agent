"""Rate limiting middleware for multi-tenant API gateway.

Token-bucket algorithm per tenant — no external dependencies.
Thread-safe for concurrent requests.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class TokenBucket:
    """Token bucket rate limiter. Thread-safe."""

    capacity: float
    refill_rate: float  # tokens per second
    tokens: float = 0.0
    last_refill: float = field(default_factory=time.monotonic)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        self.tokens = self.capacity

    def consume(self, tokens: float = 1.0) -> bool:
        """Try to consume tokens. Returns True if allowed, False if rate limited."""
        with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_refill
            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
            self.last_refill = now

            if self.tokens >= tokens:
                self.tokens -= tokens
                return True
            return False

    @property
    def retry_after(self) -> float:
        """Seconds until next token available."""
        with self._lock:
            if self.tokens >= 1.0:
                return 0.0
            return (1.0 - self.tokens) / self.refill_rate


class RateLimiter:
    """Multi-tenant rate limiter with configurable limits per plan.

    Thread-safe: uses per-bucket locks for minimal contention.
    """

    # Plan defaults: (requests_per_minute, burst_capacity)
    PLAN_DEFAULTS: dict[str, tuple[int, int]] = {
        "free": (20, 5),
        "starter": (60, 15),
        "pro": (200, 50),
        "enterprise": (1000, 200),
    }

    def __init__(self) -> None:
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def _get_bucket(self, tenant_id: str, plan: str = "free") -> TokenBucket:
        if tenant_id not in self._buckets:
            rpm, burst = self.PLAN_DEFAULTS.get(plan, self.PLAN_DEFAULTS["free"])
            self._buckets[tenant_id] = TokenBucket(
                capacity=float(burst),
                refill_rate=rpm / 60.0,  # convert per-minute to per-second
            )
        return self._buckets[tenant_id]

    def allow(self, tenant_id: str, plan: str = "free", tokens: float = 1.0) -> dict:
        """Check if request is allowed for tenant.

        Returns {"allowed": bool, "retry_after": float, "remaining": float}.
        """
        with self._lock:
            bucket = self._get_bucket(tenant_id, plan)
            allowed = bucket.consume(tokens)
            return {
                "allowed": allowed,
                "retry_after": bucket.retry_after if not allowed else 0.0,
                "remaining": max(0.0, bucket.tokens),
            }

    def configure(self, tenant_id: str, rpm: int, burst: int) -> None:
        """Override rate limits for a specific tenant."""
        with self._lock:
            self._buckets[tenant_id] = TokenBucket(
                capacity=float(burst),
                refill_rate=rpm / 60.0,
            )

    def reset(self, tenant_id: str) -> None:
        """Reset rate limiter for a tenant."""
        with self._lock:
            self._buckets.pop(tenant_id, None)

    def stats(self) -> dict:
        """Return current state of all buckets."""
        with self._lock:
            return {
                tid: {"tokens_remaining": round(b.tokens, 2), "capacity": b.capacity}
                for tid, b in self._buckets.items()
            }
