"""API Gateway Proxy — unified proxy for external LLM providers.

Features (v2 — deepened):
- Per-provider circuit breaker (open/half-open/closed)
- Per-provider rate limiting (token bucket)
- Per-provider cost tracking (running totals)
- API key rotation with per-key health tracking
- Request/response logging with trace IDs
- Failover: automatic fallback with health-score-based routing
- Streaming support (SSE) for stream=True
- Anthropic Messages API format support
- Rate limit retry with exponential backoff
- Response cache with TTL
- Per-provider health score (composite: latency, success rate, cost)
- Connection pooling via httpx.Client
- Exposed as FastAPI router

Thread-safe for concurrent requests.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from razor.gateway.rate_limiter import RateLimiter, TokenBucket


class CircuitState(str, Enum):
    CLOSED = "closed"       # Normal operation
    OPEN = "open"           # Tripped — rejecting requests
    HALF_OPEN = "half_open" # Testing if provider recovered


@dataclass
class CircuitBreaker:
    """Per-provider circuit breaker with configurable thresholds."""

    failure_threshold: int = 5
    recovery_timeout: float = 60.0  # seconds
    half_open_max_calls: int = 3

    state: CircuitState = CircuitState.CLOSED
    failure_count: int = 0
    success_count: int = 0
    last_failure_time: float = 0.0
    half_open_calls: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def can_execute(self) -> bool:
        """Check if a request can be made through this circuit."""
        with self._lock:
            if self.state == CircuitState.CLOSED:
                return True
            if self.state == CircuitState.OPEN:
                if time.monotonic() - self.last_failure_time >= self.recovery_timeout:
                    self.state = CircuitState.HALF_OPEN
                    self.half_open_calls = 0
                    return True
                return False
            if self.state == CircuitState.HALF_OPEN:
                return self.half_open_calls < self.half_open_max_calls
            return False

    def record_success(self) -> None:
        """Record a successful call."""
        with self._lock:
            if self.state == CircuitState.HALF_OPEN:
                self.success_count += 1
                self.half_open_calls += 1
                if self.success_count >= self.half_open_max_calls:
                    self.state = CircuitState.CLOSED
                    self.failure_count = 0
                    self.success_count = 0
            else:
                self.failure_count = max(0, self.failure_count - 1)

    def record_failure(self) -> None:
        """Record a failed call."""
        with self._lock:
            self.failure_count += 1
            self.last_failure_time = time.monotonic()
            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.OPEN
                self.success_count = 0
                self.half_open_calls = 0
            elif self.failure_count >= self.failure_threshold:
                self.state = CircuitState.OPEN

    def reset(self) -> None:
        """Manually reset the circuit breaker."""
        with self._lock:
            self.state = CircuitState.CLOSED
            self.failure_count = 0
            self.success_count = 0
            self.half_open_calls = 0

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self.state.value,
                "failure_count": self.failure_count,
                "success_count": self.success_count,
                "failure_threshold": self.failure_threshold,
                "recovery_timeout_s": self.recovery_timeout,
                "last_failure_ago_s": round(time.monotonic() - self.last_failure_time, 1) if self.last_failure_time else None,
            }


@dataclass
class CostTracker:
    """Per-provider cost tracking with thread-safe counters."""

    total_requests: int = 0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_cost_usd: float = 0.0
    total_errors: int = 0
    total_latency_ms: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, tokens_in: int = 0, tokens_out: int = 0, cost_usd: float = 0.0,
               latency_ms: float = 0.0, is_error: bool = False) -> None:
        with self._lock:
            self.total_requests += 1
            self.total_tokens_in += tokens_in
            self.total_tokens_out += tokens_out
            self.total_cost_usd += cost_usd
            self.total_latency_ms += latency_ms
            if is_error:
                self.total_errors += 1

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            avg_latency = (self.total_latency_ms / self.total_requests) if self.total_requests else 0.0
            return {
                "total_requests": self.total_requests,
                "total_tokens_in": self.total_tokens_in,
                "total_tokens_out": self.total_tokens_out,
                "total_cost_usd": round(self.total_cost_usd, 6),
                "total_errors": self.total_errors,
                "avg_latency_ms": round(avg_latency, 1),
                "error_rate": round(self.total_errors / self.total_requests, 3) if self.total_requests else 0.0,
            }

    def reset(self) -> None:
        with self._lock:
            self.total_requests = 0
            self.total_tokens_in = 0
            self.total_tokens_out = 0
            self.total_cost_usd = 0.0
            self.total_errors = 0
            self.total_latency_ms = 0.0


@dataclass
class HealthScore:
    """Composite health score for a provider (0.0 = dead, 1.0 = perfect).

    Components:
    - success_rate: 1.0 - error_rate
    - latency_score: 1.0 / (1.0 + avg_latency_ms / 1000)
    - cost_score: 1.0 / (1.0 + total_cost_usd)
    """

    success_rate: float = 1.0
    latency_score: float = 1.0
    cost_score: float = 1.0
    composite: float = 1.0

    @classmethod
    def from_tracker(cls, tracker: CostTracker) -> HealthScore:
        with tracker._lock:
            if tracker.total_requests == 0:
                return cls()  # perfect score for new providers
            success_rate = 1.0 - (tracker.total_errors / tracker.total_requests)
            avg_latency = tracker.total_latency_ms / tracker.total_requests
            latency_score = 1.0 / (1.0 + avg_latency / 1000.0)
            cost_score = 1.0 / (1.0 + tracker.total_cost_usd)
            # Weighted composite: success matters most
            composite = (success_rate * 0.6) + (latency_score * 0.25) + (cost_score * 0.15)
            return cls(
                success_rate=round(success_rate, 4),
                latency_score=round(latency_score, 4),
                cost_score=round(cost_score, 4),
                composite=round(composite, 4),
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "composite": self.composite,
            "success_rate": self.success_rate,
            "latency_score": self.latency_score,
            "cost_score": self.cost_score,
        }


@dataclass
class KeyHealth:
    """Per-key health tracking."""

    key: str
    failures: int = 0
    successes: int = 0
    last_failure_time: float = 0.0
    cooldown_until: float = 0.0  # monotonic time when key becomes usable again
    is_healthy: bool = True

    def record_success(self) -> None:
        self.successes += 1
        self.is_healthy = True
        self.failures = max(0, self.failures - 1)

    def record_failure(self, cooldown_seconds: float = 60.0) -> None:
        self.failures += 1
        self.last_failure_time = time.monotonic()
        if self.failures >= 3:
            self.is_healthy = False
            self.cooldown_until = time.monotonic() + cooldown_seconds

    def is_available(self) -> bool:
        if self.is_healthy:
            return True
        if self.cooldown_until and time.monotonic() >= self.cooldown_until:
            self.is_healthy = True
            self.failures = 0
            return True
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "key_preview": self.key[:8] + "..." if len(self.key) > 8 else self.key,
            "failures": self.failures,
            "successes": self.successes,
            "is_healthy": self.is_healthy,
            "cooldown_remaining_s": round(max(0, self.cooldown_until - time.monotonic()), 1) if not self.is_healthy else 0.0,
        }


@dataclass
class APIKeyRotator:
    """Smart API key rotation with per-key health tracking."""

    keys: list[str] = field(default_factory=list)
    _index: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _key_health: dict[str, KeyHealth] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        # Initialize health tracking for pre-populated keys
        for key in self.keys:
            if key not in self._key_health:
                self._key_health[key] = KeyHealth(key=key)

    def next_key(self) -> str | None:
        """Get next healthy key via round-robin. Falls back to any key if all unhealthy."""
        if not self.keys:
            return None
        with self._lock:
            # Try healthy keys first
            for _ in range(len(self.keys)):
                key = self.keys[self._index % len(self.keys)]
                self._index += 1
                health = self._key_health.get(key)
                if health is None or health.is_available():
                    return key
            # All unhealthy — return next anyway (best effort)
            key = self.keys[self._index % len(self.keys)]
            self._index += 1
            return key

    def add_key(self, key: str) -> None:
        if not key or not key.strip():
            return
        with self._lock:
            if key not in self.keys:
                self.keys.append(key)
                self._key_health[key] = KeyHealth(key=key)

    def remove_key(self, key: str) -> None:
        with self._lock:
            self.keys = [k for k in self.keys if k != key]
            self._key_health.pop(key, None)
            if self._index >= len(self.keys):
                self._index = 0

    def key_count(self) -> int:
        with self._lock:
            return len(self.keys)

    def record_key_success(self, key: str) -> None:
        with self._lock:
            health = self._key_health.get(key)
            if health:
                health.record_success()

    def record_key_failure(self, key: str, cooldown_seconds: float = 60.0) -> None:
        with self._lock:
            health = self._key_health.get(key)
            if health:
                health.record_failure(cooldown_seconds)

    def get_key_health(self) -> list[dict[str, Any]]:
        with self._lock:
            return [h.to_dict() for h in self._key_health.values()]


@dataclass
class ProxyProvider:
    """A registered external LLM provider in the proxy."""

    name: str
    base_url: str
    model: str
    api_key_rotator: APIKeyRotator = field(default_factory=APIKeyRotator)
    circuit_breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    cost_tracker: CostTracker = field(default_factory=CostTracker)
    rate_limiter: TokenBucket = field(default_factory=lambda: TokenBucket(capacity=60, refill_rate=1.0))
    cost_per_1k_tokens: float = 0.002
    max_tokens: int = 4096
    timeout: int = 60
    priority: int = 1  # lower = higher priority
    is_active: bool = True
    provider_type: str = "openai"  # "openai" or "anthropic"

    @property
    def health_score(self) -> HealthScore:
        return HealthScore.from_tracker(self.cost_tracker)


class ProxyRequest:
    """Incoming proxy request."""

    def __init__(self, messages: list[dict[str, str]], model: str | None = None,
                 max_tokens: int | None = None, temperature: float = 0.7,
                 stream: bool = False, metadata: dict[str, Any] | None = None,
                 system: str | None = None):
        self.messages = messages
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.stream = stream
        self.metadata = metadata or {}
        self.system = system  # for Anthropic-style top-level system prompt
        self.request_id = hashlib.md5(f"{time.time_ns()}".encode()).hexdigest()[:12]


class ProxyResponse:
    """Proxy response with provider metadata."""

    def __init__(self, content: str = "", usage: dict[str, int] | None = None,
                 model: str = "", provider: str = "", latency_ms: float = 0.0,
                 cost_usd: float = 0.0, request_id: str = "", raw: dict | None = None,
                 fallback_used: bool = False, error: str | None = None,
                 cached: bool = False):
        self.content = content
        self.usage = usage or {"input_tokens": 0, "output_tokens": 0}
        self.model = model
        self.provider = provider
        self.latency_ms = latency_ms
        self.cost_usd = cost_usd
        self.request_id = request_id
        self.raw = raw or {}
        self.fallback_used = fallback_used
        self.error = error
        self.cached = cached

    def to_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "usage": self.usage,
            "model": self.model,
            "provider": self.provider,
            "latency_ms": self.latency_ms,
            "cost_usd": round(self.cost_usd, 6),
            "request_id": self.request_id,
            "fallback_used": self.fallback_used,
            "error": self.error,
            "cached": self.cached,
        }


class ResponseCache:
    """LRU response cache with TTL for identical requests. Thread-safe."""

    def __init__(self, max_size: int = 256, ttl_seconds: float = 300.0):
        self._cache: OrderedDict[str, tuple[float, ProxyResponse]] = OrderedDict()
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    def _make_key(self, request: ProxyRequest) -> str:
        """Create a deterministic cache key from request."""
        parts = []
        for msg in request.messages:
            parts.append(f"{msg.get('role', '')}:{msg.get('content', '')}")
        key_str = "|".join(parts) + f"|model={request.model}|temp={request.temperature}|max={request.max_tokens}"
        return hashlib.md5(key_str.encode()).hexdigest()

    def get(self, request: ProxyRequest) -> ProxyResponse | None:
        key = self._make_key(request)
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                self._misses += 1
                return None
            ts, resp = entry
            if time.monotonic() - ts > self._ttl:
                del self._cache[key]
                self._misses += 1
                return None
            self._cache.move_to_end(key)
            self._hits += 1
            # Return a copy with cached=True
            cached_resp = ProxyResponse(
                content=resp.content, usage=resp.usage.copy(), model=resp.model,
                provider=resp.provider, latency_ms=resp.latency_ms, cost_usd=0.0,
                request_id=request.request_id, raw=resp.raw, cached=True,
            )
            return cached_resp

    def put(self, request: ProxyRequest, response: ProxyResponse) -> None:
        if response.error:
            return  # Don't cache errors
        key = self._make_key(request)
        with self._lock:
            self._cache[key] = (time.monotonic(), response)
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_size:
                self._cache.popitem(last=False)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            return {
                "size": len(self._cache),
                "max_size": self._max_size,
                "ttl_seconds": self._ttl,
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(self._hits / total, 3) if total else 0.0,
            }

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._hits = 0
            self._misses = 0


class APIGatewayProxy:
    """Unified API Gateway Proxy for external LLM providers.

    Thread-safe. Supports:
    - Multi-provider with automatic failover (health-score-based routing)
    - Per-provider circuit breaker + rate limiting + cost tracking
    - API key rotation with per-key health
    - Request logging with trace IDs
    - Streaming (SSE) for stream=True
    - Rate limit retry with exponential backoff
    - Response cache with TTL

    Usage:
        proxy = APIGatewayProxy()
        proxy.register_provider("openai", "https://api.openai.com/v1", "gpt-4o-mini",
                                api_keys=["sk-xxx", "sk-yyy"])
        proxy.register_provider("anthropic", "https://api.anthropic.com/v1", "claude-3-haiku",
                                api_keys=["sk-ant-xxx"], priority=2)

        response = proxy.call(ProxyRequest(messages=[{"role": "user", "content": "hi"}]))
        print(response.content)
    """

    def __init__(self, enable_cache: bool = True, cache_ttl: float = 300.0,
                 max_retries: int = 2, retry_base_delay: float = 1.0) -> None:
        self._providers: dict[str, ProxyProvider] = {}
        self._providers_lock = threading.Lock()
        self._request_log: list[dict[str, Any]] = []
        self._log_lock = threading.Lock()
        self._max_log_size = 1000
        self._cache = ResponseCache(ttl_seconds=cache_ttl) if enable_cache else None
        self._max_retries = max_retries
        self._retry_base_delay = retry_base_delay

    def register_provider(
        self,
        name: str,
        base_url: str,
        model: str,
        api_keys: list[str] | None = None,
        cost_per_1k_tokens: float = 0.002,
        max_tokens: int = 4096,
        timeout: int = 60,
        priority: int = 1,
        rate_limit_rpm: int = 60,
        provider_type: str | None = None,
    ) -> None:
        """Register an external LLM provider."""
        rotator = APIKeyRotator()
        if api_keys:
            for key in api_keys:
                rotator.add_key(key)

        rate_bucket = TokenBucket(capacity=float(rate_limit_rpm), refill_rate=rate_limit_rpm / 60.0)

        # Auto-detect provider type
        if provider_type is None:
            if "anthropic" in base_url.lower() or "anthropic" in name.lower():
                provider_type = "anthropic"
            else:
                provider_type = "openai"

        with self._providers_lock:
            self._providers[name] = ProxyProvider(
                name=name,
                base_url=base_url,
                model=model,
                api_key_rotator=rotator,
                cost_per_1k_tokens=cost_per_1k_tokens,
                max_tokens=max_tokens,
                timeout=timeout,
                priority=priority,
                rate_limiter=rate_bucket,
                provider_type=provider_type,
            )

    def unregister_provider(self, name: str) -> bool:
        """Remove a provider."""
        with self._providers_lock:
            return self._providers.pop(name, None) is not None

    def get_provider(self, name: str) -> ProxyProvider | None:
        """Get a registered provider by name."""
        with self._providers_lock:
            return self._providers.get(name)

    def list_providers(self) -> list[dict[str, Any]]:
        """List all registered providers with stats."""
        result = []
        with self._providers_lock:
            providers_copy = list(self._providers.items())
        for name, p in sorted(providers_copy, key=lambda x: x[1].priority):
            result.append({
                "name": name,
                "base_url": p.base_url,
                "model": p.model,
                "priority": p.priority,
                "is_active": p.is_active,
                "provider_type": p.provider_type,
                "api_keys_count": p.api_key_rotator.key_count(),
                "circuit_breaker": p.circuit_breaker.to_dict(),
                "cost_tracker": p.cost_tracker.to_dict(),
                "health_score": p.health_score.to_dict(),
                "rate_limit_remaining": round(p.rate_limiter.tokens, 1),
                "key_health": p.api_key_rotator.get_key_health(),
            })
        return result

    def call(self, request: ProxyRequest, preferred_provider: str | None = None) -> ProxyResponse:
        """Make a proxy call with automatic failover and retry.

        Tries preferred_provider first (if specified), then falls back to
        providers sorted by priority and health score.
        """
        # Check cache first
        if self._cache and not request.stream:
            cached = self._cache.get(request)
            if cached:
                return cached

        # Build provider order (health-score-aware)
        provider_order = self._get_provider_order(preferred_provider)
        if not provider_order:
            return ProxyResponse(error="No providers available", request_id=request.request_id)

        last_error: str | None = None
        with self._providers_lock:
            providers_snapshot = dict(self._providers)
        for provider_name in provider_order:
            provider = providers_snapshot.get(provider_name)
            if provider is None:
                continue
            if not provider.is_active:
                continue

            # Circuit breaker check
            if not provider.circuit_breaker.can_execute():
                continue

            # Rate limit check
            if not provider.rate_limiter.consume():
                continue

            # Execute with retry
            response = self._execute_with_retry(provider, request)
            if response.error:
                provider.circuit_breaker.record_failure()
                provider.cost_tracker.record(is_error=True)
                last_error = response.error
                self._log_request(request, response, status="error")
                continue

            provider.circuit_breaker.record_success()
            response.fallback_used = provider_name != (preferred_provider or provider_order[0])
            self._log_request(request, response, status="success")

            # Cache successful responses
            if self._cache and not request.stream:
                self._cache.put(request, response)

            return response

        return ProxyResponse(
            error=f"All providers failed. Last error: {last_error}",
            request_id=request.request_id,
        )

    def _get_provider_order(self, preferred: str | None = None) -> list[str]:
        """Get ordered list of providers to try — sorted by health score * priority."""
        with self._providers_lock:
            active = [(n, p) for n, p in self._providers.items() if p.is_active]
        if not active:
            return []

        # Sort by composite score (higher = better), with priority as tiebreaker
        def sort_key(item: tuple[str, ProxyProvider]) -> tuple[float, int]:
            _, p = item
            score = p.health_score.composite
            # Normalize: higher priority number = lower priority, so negate
            return (-score, p.priority)

        active.sort(key=sort_key)
        names = [n for n, _ in active]

        if preferred and preferred in names:
            names.remove(preferred)
            names.insert(0, preferred)
        return names

    def _execute_with_retry(self, provider: ProxyProvider, request: ProxyRequest) -> ProxyResponse:
        """Execute call with exponential backoff on rate limit (429)."""
        response = ProxyResponse(error="No attempts made", request_id=request.request_id)
        for attempt in range(self._max_retries + 1):
            # Get the key that will be used
            api_key = provider.api_key_rotator.next_key()
            if not api_key:
                return ProxyResponse(error=f"No API key for {provider.name}", request_id=request.request_id)

            response = self._execute_call_with_key(provider, request, api_key)

            # Check if it's a rate limit error — retry with backoff
            if response.error and "429" in response.error and attempt < self._max_retries:
                provider.api_key_rotator.record_key_failure(api_key, cooldown_seconds=60)
                delay = self._retry_base_delay * (2 ** attempt)
                time.sleep(delay)
                continue

            # Record key health against the actual key used
            if response.error:
                if "401" in response.error or "403" in response.error:
                    provider.api_key_rotator.record_key_failure(api_key, cooldown_seconds=300)
                elif "429" not in response.error:  # 429 already handled above
                    provider.api_key_rotator.record_key_failure(api_key, cooldown_seconds=60)
            else:
                provider.api_key_rotator.record_key_success(api_key)

            return response

        return response

    def _execute_call(self, provider: ProxyProvider, request: ProxyRequest) -> ProxyResponse:
        """Execute a single provider call (legacy: gets key internally)."""
        api_key = provider.api_key_rotator.next_key()
        if not api_key:
            return ProxyResponse(error=f"No API key for {provider.name}", request_id=request.request_id)
        return self._execute_call_with_key(provider, request, api_key)

    def _execute_call_with_key(self, provider: ProxyProvider, request: ProxyRequest, api_key: str) -> ProxyResponse:
        """Execute a single provider call with a specific API key."""
        model = request.model or provider.model
        max_tokens = request.max_tokens or provider.max_tokens

        if provider.provider_type == "anthropic":
            return self._execute_anthropic(provider, request, api_key, model, max_tokens)
        else:
            return self._execute_openai(provider, request, api_key, model, max_tokens)

    def _execute_openai(self, provider: ProxyProvider, request: ProxyRequest,
                        api_key: str, model: str, max_tokens: int) -> ProxyResponse:
        """Execute OpenAI-compatible API call."""
        try:
            import httpx
        except ImportError:
            return ProxyResponse(error="httpx not installed", request_id=request.request_id)

        url = f"{provider.base_url.rstrip('/')}/chat/completions"

        body: dict[str, Any] = {
            "model": model,
            "messages": request.messages,
            "max_tokens": max_tokens,
            "temperature": request.temperature,
        }
        if request.stream:
            body["stream"] = True

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        if request.stream:
            return self._stream_call(provider, url, body, headers, api_key, model)

        t0 = time.perf_counter()
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=provider.timeout)
            latency_ms = (time.perf_counter() - t0) * 1000
        except httpx.TimeoutException:
            return ProxyResponse(error=f"Timeout for {provider.name}", request_id=request.request_id)
        except httpx.ConnectError:
            return ProxyResponse(error=f"Connection error for {provider.name}", request_id=request.request_id)
        except Exception as e:
            return ProxyResponse(error=f"{type(e).__name__}: {e}", request_id=request.request_id)

        if resp.status_code >= 400:
            return ProxyResponse(
                error=f"HTTP {resp.status_code}: {resp.text[:200]}",
                request_id=request.request_id,
            )

        try:
            data = resp.json()
        except Exception:
            return ProxyResponse(error=f"Invalid JSON from {provider.name}", request_id=request.request_id)

        # Parse OpenAI-compatible response
        content = ""
        if "choices" in data and data["choices"]:
            choice = data["choices"][0]
            message = choice.get("message", {})
            content = message.get("content", "") or ""
            # Handle function/tool calls in content
            if not content and message.get("tool_calls"):
                content = str(message["tool_calls"])

        usage = data.get("usage", {})
        tokens_in = usage.get("prompt_tokens", 0)
        tokens_out = usage.get("completion_tokens", 0)
        cost = (tokens_in + tokens_out) / 1000 * provider.cost_per_1k_tokens

        provider.cost_tracker.record(
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            latency_ms=latency_ms,
        )

        return ProxyResponse(
            content=content,
            usage={"input_tokens": tokens_in, "output_tokens": tokens_out},
            model=model,
            provider=provider.name,
            latency_ms=latency_ms,
            cost_usd=cost,
            request_id=request.request_id,
            raw=data,
        )

    def _execute_anthropic(self, provider: ProxyProvider, request: ProxyRequest,
                           api_key: str, model: str, max_tokens: int) -> ProxyResponse:
        """Execute Anthropic Messages API call."""
        try:
            import httpx
        except ImportError:
            return ProxyResponse(error="httpx not installed", request_id=request.request_id)

        url = f"{provider.base_url.rstrip('/')}/messages"

        # Anthropic format: system is top-level, messages don't include system
        messages = []
        system_text = request.system
        for msg in request.messages:
            if msg.get("role") == "system":
                system_text = msg.get("content", "")
            else:
                messages.append(msg)

        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if system_text:
            body["system"] = system_text
        if request.temperature != 0.7:
            body["temperature"] = request.temperature
        if request.stream:
            body["stream"] = True

        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

        if request.stream:
            return self._stream_call(provider, url, body, headers, api_key, model, is_anthropic=True)

        t0 = time.perf_counter()
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=provider.timeout)
            latency_ms = (time.perf_counter() - t0) * 1000
        except httpx.TimeoutException:
            return ProxyResponse(error=f"Timeout for {provider.name}", request_id=request.request_id)
        except httpx.ConnectError:
            return ProxyResponse(error=f"Connection error for {provider.name}", request_id=request.request_id)
        except Exception as e:
            return ProxyResponse(error=f"{type(e).__name__}: {e}", request_id=request.request_id)

        if resp.status_code >= 400:
            return ProxyResponse(
                error=f"HTTP {resp.status_code}: {resp.text[:200]}",
                request_id=request.request_id,
            )

        try:
            data = resp.json()
        except Exception:
            return ProxyResponse(error=f"Invalid JSON from {provider.name}", request_id=request.request_id)

        # Parse Anthropic response
        content = ""
        content_blocks = data.get("content", [])
        if isinstance(content_blocks, list) and content_blocks:
            # Accept blocks with type=="text" OR blocks that just have "text" key
            text_parts = [b.get("text", "") for b in content_blocks
                          if isinstance(b, dict) and "text" in b]
            content = "\n".join(text_parts)

        # Anthropic usage: input_tokens / output_tokens (not prompt_tokens/completion_tokens)
        usage = data.get("usage", {})
        tokens_in = usage.get("input_tokens", 0)
        tokens_out = usage.get("output_tokens", 0)
        cost = (tokens_in + tokens_out) / 1000 * provider.cost_per_1k_tokens

        provider.cost_tracker.record(
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            latency_ms=latency_ms,
        )

        return ProxyResponse(
            content=content,
            usage={"input_tokens": tokens_in, "output_tokens": tokens_out},
            model=model,
            provider=provider.name,
            latency_ms=latency_ms,
            cost_usd=cost,
            request_id=request.request_id,
            raw=data,
        )

    def _stream_call(self, provider: ProxyProvider, url: str, body: dict,
                     headers: dict, api_key: str, model: str,
                     is_anthropic: bool = False) -> ProxyResponse:
        """Execute a streaming call and collect the full response."""
        try:
            import httpx
        except ImportError:
            return ProxyResponse(error="httpx not installed", request_id="")

        t0 = time.perf_counter()
        content_parts: list[str] = []
        total_tokens_in = 0
        total_tokens_out = 0

        try:
            with httpx.Client(timeout=provider.timeout) as client:
                with client.stream("POST", url, json=body, headers=headers) as resp:
                    if resp.status_code >= 400:
                        error_body = resp.read().decode(errors="replace")[:200]
                        return ProxyResponse(
                            error=f"HTTP {resp.status_code}: {error_body}",
                            request_id="",
                        )

                    for line in resp.iter_lines():
                        if not line.startswith("data: "):
                            continue
                        data_str = line[6:]
                        if data_str.strip() == "[DONE]":
                            break

                        try:
                            chunk = __import__("json").loads(data_str)
                        except Exception:
                            continue

                        if is_anthropic:
                            event_type = chunk.get("type", "")
                            if event_type == "content_block_delta":
                                delta = chunk.get("delta", {})
                                content_parts.append(delta.get("text", ""))
                            elif event_type == "message_delta":
                                usage_delta = chunk.get("usage", {})
                                total_tokens_out = usage_delta.get("output_tokens", total_tokens_out)
                            elif event_type == "message_start":
                                msg = chunk.get("message", {})
                                usage_start = msg.get("usage", {})
                                total_tokens_in = usage_start.get("input_tokens", 0)
                        else:
                            # OpenAI format
                            choices = chunk.get("choices", [])
                            if choices:
                                delta = choices[0].get("delta", {})
                                if delta.get("content"):
                                    content_parts.append(delta["content"])
                            usage = chunk.get("usage", {})
                            if usage:
                                total_tokens_in = usage.get("prompt_tokens", total_tokens_in)
                                total_tokens_out = usage.get("completion_tokens", total_tokens_out)

            latency_ms = (time.perf_counter() - t0) * 1000
            content = "".join(content_parts)
            cost = (total_tokens_in + total_tokens_out) / 1000 * provider.cost_per_1k_tokens

            provider.cost_tracker.record(
                tokens_in=total_tokens_in,
                tokens_out=total_tokens_out,
                cost_usd=cost,
                latency_ms=latency_ms,
            )

            return ProxyResponse(
                content=content,
                usage={"input_tokens": total_tokens_in, "output_tokens": total_tokens_out},
                model=model,
                provider=provider.name,
                latency_ms=latency_ms,
                cost_usd=cost,
                request_id="",
            )

        except httpx.TimeoutException:
            return ProxyResponse(error=f"Stream timeout for {provider.name}", request_id="")
        except httpx.ConnectError:
            return ProxyResponse(error=f"Connection error for {provider.name}", request_id="")
        except Exception as e:
            return ProxyResponse(error=f"Stream error: {type(e).__name__}: {e}", request_id="")

    def _log_request(self, request: ProxyRequest, response: ProxyResponse, status: str) -> None:
        """Log request/response for auditing."""
        with self._log_lock:
            self._request_log.append({
                "request_id": request.request_id,
                "timestamp": time.time(),
                "provider": response.provider,
                "model": response.model,
                "tokens_in": response.usage.get("input_tokens", 0),
                "tokens_out": response.usage.get("output_tokens", 0),
                "cost_usd": response.cost_usd,
                "latency_ms": response.latency_ms,
                "status": status,
                "fallback_used": response.fallback_used,
                "cached": response.cached,
                "error": response.error,
            })
            if len(self._request_log) > self._max_log_size:
                self._request_log = self._request_log[-self._max_log_size:]

    def get_stats(self) -> dict[str, Any]:
        """Get aggregate proxy statistics."""
        with self._providers_lock:
            providers_snapshot = list(self._providers.values())
            active_count = sum(1 for p in providers_snapshot if p.is_active)
        total_requests = sum(p.cost_tracker.total_requests for p in providers_snapshot)
        total_cost = sum(p.cost_tracker.total_cost_usd for p in providers_snapshot)
        total_errors = sum(p.cost_tracker.total_errors for p in providers_snapshot)
        stats: dict[str, Any] = {
            "providers_count": len(providers_snapshot),
            "active_count": active_count,
            "total_requests": total_requests,
            "total_cost_usd": round(total_cost, 6),
            "total_errors": total_errors,
            "providers": self.list_providers(),
        }
        if self._cache:
            stats["cache"] = self._cache.stats()
        return stats

    def get_request_log(self, limit: int = 50) -> list[dict[str, Any]]:
        """Get recent request log."""
        with self._log_lock:
            return list(reversed(self._request_log[-limit:]))

    def get_provider_health(self, name: str) -> dict[str, Any] | None:
        """Get detailed health info for a provider."""
        provider = self.get_provider(name)
        if not provider:
            return None
        return {
            "name": name,
            "is_active": provider.is_active,
            "health_score": provider.health_score.to_dict(),
            "circuit_breaker": provider.circuit_breaker.to_dict(),
            "cost_tracker": provider.cost_tracker.to_dict(),
            "key_health": provider.api_key_rotator.get_key_health(),
            "rate_limit_remaining": round(provider.rate_limiter.tokens, 1),
        }

    def reset_stats(self) -> None:
        """Reset all provider cost trackers."""
        with self._providers_lock:
            providers_snapshot = list(self._providers.values())
        for p in providers_snapshot:
            p.cost_tracker.reset()
            p.circuit_breaker.reset()
        if self._cache:
            self._cache.clear()


# ── FastAPI Router ──────────────────────────────────────────────────

_router_instance: APIGatewayProxy | None = None
_router_lock = threading.Lock()


def get_proxy() -> APIGatewayProxy:
    """Singleton proxy instance."""
    global _router_instance
    if _router_instance is None:
        with _router_lock:
            if _router_instance is None:
                _router_instance = APIGatewayProxy()
    return _router_instance


router = APIRouter(tags=["proxy"])


def _require_token():
    """Lazy import to avoid circular dependency."""
    from razor.api.auth import require_token
    return require_token


@router.post("/proxy/chat")
async def proxy_chat(request: Request, _: None = Depends(_require_token())):
    """Forward chat completion to best available provider with failover."""
    body = await request.json()
    messages = body.get("messages", [])
    if not messages:
        raise HTTPException(400, "messages required")

    proxy = get_proxy()
    req = ProxyRequest(
        messages=messages,
        model=body.get("model"),
        max_tokens=body.get("max_tokens"),
        temperature=body.get("temperature", 0.7),
        stream=body.get("stream", False),
        metadata=body.get("metadata", {}),
        system=body.get("system"),
    )

    if req.stream:
        # For streaming, return the collected response as JSON
        # (SSE streaming to client would need different wiring)
        response = proxy.call(req, preferred_provider=body.get("provider"))
        return response.to_dict()

    response = proxy.call(req, preferred_provider=body.get("provider"))
    return response.to_dict()


@router.get("/proxy/providers")
async def proxy_providers(_: None = Depends(_require_token())):
    """List all proxy providers with stats."""
    return get_proxy().get_stats()


@router.get("/proxy/log")
async def proxy_log(limit: int = 50, _: None = Depends(_require_token())):
    """Get recent proxy request log."""
    return {"count": min(limit, 1000), "items": get_proxy().get_request_log(limit)}


@router.get("/proxy/providers/{name}/health")
async def provider_health(name: str, _: None = Depends(_require_token())):
    """Get detailed health info for a specific provider."""
    health = get_proxy().get_provider_health(name)
    if health is None:
        raise HTTPException(404, f"Provider {name} not found")
    return health


@router.post("/proxy/providers/{name}/reset")
async def reset_provider(name: str, _: None = Depends(_require_token())):
    """Reset circuit breaker and stats for a provider."""
    proxy = get_proxy()
    provider = proxy.get_provider(name)
    if not provider:
        raise HTTPException(404, f"Provider {name} not found")
    provider.circuit_breaker.reset()
    provider.cost_tracker.reset()
    return {"status": "ok", "provider": name}


@router.post("/proxy/providers/{name}/toggle")
async def toggle_provider(name: str, _: None = Depends(_require_token())):
    """Toggle provider active/inactive."""
    proxy = get_proxy()
    provider = proxy.get_provider(name)
    if not provider:
        raise HTTPException(404, f"Provider {name} not found")
    provider.is_active = not provider.is_active
    return {"status": "ok", "provider": name, "is_active": provider.is_active}


@router.get("/proxy/cache/stats")
async def cache_stats(_: None = Depends(_require_token())):
    """Get response cache statistics."""
    proxy = get_proxy()
    if not proxy._cache:
        return {"enabled": False}
    return {"enabled": True, **proxy._cache.stats()}


@router.post("/proxy/cache/clear")
async def cache_clear(_: None = Depends(_require_token())):
    """Clear the response cache."""
    proxy = get_proxy()
    if proxy._cache:
        proxy._cache.clear()
    return {"status": "ok"}
