"""API Gateway Proxy — unified proxy for external LLM providers.

Features:
- Per-provider circuit breaker (open/half-open/closed)
- Per-provider rate limiting (token bucket)
- Per-provider cost tracking (running totals)
- API key rotation (multiple keys per provider, round-robin)
- Request/response logging with trace IDs
- Failover: automatic fallback to next available provider
- Exposed as FastAPI router

Zero external deps beyond httpx (already in project).
Thread-safe for concurrent requests.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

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
class APIKeyRotator:
    """Round-robin API key rotation for a provider."""

    keys: list[str] = field(default_factory=list)
    _index: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def next_key(self) -> str | None:
        if not self.keys:
            return None
        with self._lock:
            key = self.keys[self._index % len(self.keys)]
            self._index += 1
            return key

    def add_key(self, key: str) -> None:
        if not key or not key.strip():
            return
        with self._lock:
            if key not in self.keys:
                self.keys.append(key)

    def remove_key(self, key: str) -> None:
        with self._lock:
            self.keys = [k for k in self.keys if k != key]
            if self._index >= len(self.keys):
                self._index = 0

    def key_count(self) -> int:
        with self._lock:
            return len(self.keys)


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


class ProxyRequest:
    """Incoming proxy request."""

    def __init__(self, messages: list[dict[str, str]], model: str | None = None,
                 max_tokens: int | None = None, temperature: float = 0.7,
                 stream: bool = False, metadata: dict[str, Any] | None = None):
        self.messages = messages
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.stream = stream
        self.metadata = metadata or {}
        self.request_id = hashlib.md5(f"{time.time_ns()}".encode()).hexdigest()[:12]


class ProxyResponse:
    """Proxy response with provider metadata."""

    def __init__(self, content: str = "", usage: dict[str, int] | None = None,
                 model: str = "", provider: str = "", latency_ms: float = 0.0,
                 cost_usd: float = 0.0, request_id: str = "", raw: dict | None = None,
                 fallback_used: bool = False, error: str | None = None):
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
        }


class APIGatewayProxy:
    """Unified API Gateway Proxy for external LLM providers.

    Thread-safe. Supports:
    - Multi-provider with automatic failover
    - Per-provider circuit breaker + rate limiting + cost tracking
    - API key rotation per provider
    - Request logging with trace IDs

    Usage:
        proxy = APIGatewayProxy()
        proxy.register_provider("openai", "https://api.openai.com/v1", "gpt-4o-mini",
                                api_keys=["sk-xxx", "sk-yyy"])
        proxy.register_provider("anthropic", "https://api.anthropic.com/v1", "claude-3-haiku",
                                api_keys=["sk-ant-xxx"], priority=2)

        response = proxy.call(ProxyRequest(messages=[{"role": "user", "content": "hi"}]))
        print(response.content)
    """

    def __init__(self) -> None:
        self._providers: dict[str, ProxyProvider] = {}
        self._providers_lock = threading.Lock()
        self._request_log: list[dict[str, Any]] = []
        self._log_lock = threading.Lock()
        self._max_log_size = 1000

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
    ) -> None:
        """Register an external LLM provider."""
        rotator = APIKeyRotator()
        if api_keys:
            for key in api_keys:
                rotator.add_key(key)

        rate_bucket = TokenBucket(capacity=float(rate_limit_rpm), refill_rate=rate_limit_rpm / 60.0)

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
                "api_keys_count": p.api_key_rotator.key_count(),
                "circuit_breaker": p.circuit_breaker.to_dict(),
                "cost_tracker": p.cost_tracker.to_dict(),
                "rate_limit_remaining": round(p.rate_limiter.tokens, 1),
            })
        return result

    def call(self, request: ProxyRequest, preferred_provider: str | None = None) -> ProxyResponse:
        """Make a proxy call with automatic failover.

        Tries preferred_provider first (if specified), then falls back to
        providers sorted by priority.
        """
        # Build provider order
        provider_order = self._get_provider_order(preferred_provider)
        if not provider_order:
            return ProxyResponse(error="No providers available", request_id=request.request_id)

        last_error: str | None = None
        for provider_name in provider_order:
            provider = self._providers[provider_name]
            if not provider.is_active:
                continue

            # Circuit breaker check
            if not provider.circuit_breaker.can_execute():
                continue

            # Rate limit check
            if not provider.rate_limiter.consume():
                continue

            # Execute the call
            response = self._execute_call(provider, request)
            if response.error:
                provider.circuit_breaker.record_failure()
                provider.cost_tracker.record(is_error=True)
                last_error = response.error
                self._log_request(request, response, status="error")
                continue

            provider.circuit_breaker.record_success()
            response.fallback_used = provider_name != (preferred_provider or provider_order[0])
            self._log_request(request, response, status="success")
            return response

        return ProxyResponse(
            error=f"All providers failed. Last error: {last_error}",
            request_id=request.request_id,
        )

    def _get_provider_order(self, preferred: str | None = None) -> list[str]:
        """Get ordered list of providers to try."""
        with self._providers_lock:
            active = [(n, p) for n, p in self._providers.items() if p.is_active]
        if not active:
            return []
        active.sort(key=lambda x: x[1].priority)

        names = [n for n, _ in active]
        if preferred and preferred in names:
            names.remove(preferred)
            names.insert(0, preferred)
        return names

    def _execute_call(self, provider: ProxyProvider, request: ProxyRequest) -> ProxyResponse:
        """Execute a single provider call."""
        try:
            import httpx
        except ImportError:
            return ProxyResponse(error="httpx not installed", request_id=request.request_id)

        api_key = provider.api_key_rotator.next_key()
        if not api_key:
            return ProxyResponse(error=f"No API key for {provider.name}", request_id=request.request_id)

        url = f"{provider.base_url.rstrip('/')}/chat/completions"
        model = request.model or provider.model
        max_tokens = request.max_tokens or provider.max_tokens

        body = {
            "model": model,
            "messages": request.messages,
            "max_tokens": max_tokens,
            "temperature": request.temperature,
        }

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        # Anthropic-style providers need different headers
        if "anthropic" in provider.base_url.lower() or "anthropic" in provider.name.lower():
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
            body = {
                "model": model,
                "messages": request.messages,
                "max_tokens": max_tokens,
            }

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
            content = data["choices"][0].get("message", {}).get("content", "")
        # Anthropic format
        elif "content" in data and isinstance(data["content"], list) and data["content"]:
            content = data["content"][0].get("text", "")

        usage = data.get("usage", {})
        tokens_in = usage.get("prompt_tokens", 0)
        tokens_out = usage.get("completion_tokens", 0)
        cost = (tokens_in + tokens_out) / 1000 * provider.cost_per_1k_tokens

        # Record cost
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
                "error": response.error,
            })
            if len(self._request_log) > self._max_log_size:
                self._request_log = self._request_log[-self._max_log_size:]

    def get_stats(self) -> dict[str, Any]:
        """Get aggregate proxy statistics."""
        with self._providers_lock:
            providers_snapshot = list(self._providers.values())
        total_requests = sum(p.cost_tracker.total_requests for p in providers_snapshot)
        total_cost = sum(p.cost_tracker.total_cost_usd for p in providers_snapshot)
        total_errors = sum(p.cost_tracker.total_errors for p in providers_snapshot)
        return {
            "providers_count": len(self._providers),
            "active_count": sum(1 for p in self._providers.values() if p.is_active),
            "total_requests": total_requests,
            "total_cost_usd": round(total_cost, 6),
            "total_errors": total_errors,
            "providers": self.list_providers(),
        }

    def get_request_log(self, limit: int = 50) -> list[dict[str, Any]]:
        """Get recent request log."""
        with self._log_lock:
            return list(reversed(self._request_log[-limit:]))

    def reset_stats(self) -> None:
        """Reset all provider cost trackers."""
        with self._providers_lock:
            providers_snapshot = list(self._providers.values())
        for p in providers_snapshot:
            p.cost_tracker.reset()
            p.circuit_breaker.reset()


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
    )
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
