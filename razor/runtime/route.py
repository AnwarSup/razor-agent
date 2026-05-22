"""RazorRoute — smart provider failover chain."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class FailoverAttempt:
    provider: str
    model: str | None
    status: str
    reason: str
    cost_estimate_usd: float = 0.0
    latency_ms: int = 0


class RazorRoute:
    """Provider failover orchestration.

    Strategy:
      1. Try preferred provider from router.
      2. On failure/empty response, move through fallback chain.
      3. Preserve attempt list for auditing and insight metrics.
    """

    def __init__(self, registry, shield=None, cache=None, reliability=None, max_attempts: int = 3):
        self.registry = registry
        self.shield = shield
        self.cache = cache
        self.reliability = reliability
        self.max_attempts = max_attempts

    def build_chain(self, preferred: str | None = None, exclude: set[str] | None = None) -> list[Any]:
        exclude = exclude or set()
        providers = [p for p in self.registry.list(kind="llm") if p.is_available() and p.name not in exclude]
        if self.reliability:
            providers = self.reliability.sort_by_reliability(providers)
        else:
            providers.sort(key=lambda p: (p.cost_per_1k_tokens_usd, -p.intelligence_score, p.avg_latency_ms, -getattr(p, "priority", 0)))
        if preferred:
            pref = [p for p in providers if p.name == preferred]
            rest = [p for p in providers if p.name != preferred]
            return pref + rest
        return providers

    def call(self, prompt: str, input_tokens: int, output_tokens: int, preferred: str | None = None, model: str | None = None, tenant_id: str = "system", signature: str | None = None, mode: str = "agentic") -> tuple[str, dict[str, Any]]:
        attempts: list[FailoverAttempt] = []

        if self.cache and signature:
            hit = self.cache.lookup(signature=signature, input_text=prompt, tenant_id=tenant_id)
            if hit:
                attempts.append(FailoverAttempt(provider=hit.provider, model=hit.model, status="cache_hit", reason=f"RazorCache score={hit.score:.2f}"))
                return hit.output, {
                    "attempts": [a.__dict__ for a in attempts],
                    "cache_hit": True,
                    "provider": hit.provider,
                    "model": hit.model,
                    "saved_cost_usd": hit.saved_cost_usd,
                    "saved_tokens": hit.saved_tokens,
                    "route_reason": f"cache_hit score={hit.score:.2f}",
                }

        chain = self.build_chain(preferred=preferred)
        last_error: str = ""
        for provider in chain[: self.max_attempts]:
            try:
                response = provider.call(prompt=prompt, input_tokens=input_tokens, output_tokens=output_tokens)
                content = self._extract_content(response)
                if self.shield:
                    report = self.shield.scan(content)
                    if report.status == "blocked":
                        attempts.append(FailoverAttempt(provider=provider.name, model=getattr(provider, "model", None), status="blocked", reason="RazorShield blocked response"))
                        last_error = "blocked_by_shield"
                        continue
                if content:
                    latency_ms = getattr(provider, "avg_latency_ms", 0)
                    if self.reliability:
                        self.reliability.record(provider.name, success=True, latency_ms=latency_ms)
                    attempts.append(FailoverAttempt(provider=provider.name, model=getattr(provider, "model", None), status="ok", reason="success", cost_estimate_usd=self._cost(provider, input_tokens, output_tokens), latency_ms=latency_ms))
                    if self.cache and signature:
                        self.cache.put(
                            signature=signature,
                            input_text=prompt,
                            output=content,
                            provider=provider.name,
                            model=getattr(provider, "model", None),
                            cost_usd=self._cost(provider, input_tokens, output_tokens),
                            tokens_used=input_tokens + output_tokens,
                            tenant_id=tenant_id,
                        )
                    return content, {
                        "attempts": [a.__dict__ for a in attempts],
                        "cache_hit": False,
                        "provider": provider.name,
                        "model": getattr(provider, "model", None),
                        "saved_cost_usd": 0.0,
                        "saved_tokens": 0,
                        "route_reason": f"success via {provider.name}",
                    }
                attempts.append(FailoverAttempt(provider=provider.name, model=getattr(provider, "model", None), status="empty", reason="empty response"))
                if self.reliability:
                    self.reliability.record(provider.name, success=False, latency_ms=0)
                last_error = "empty_response"
            except Exception as exc:
                attempts.append(FailoverAttempt(provider=provider.name, model=getattr(provider, "model", None), status="error", reason=str(exc)))
                if self.reliability:
                    self.reliability.record(provider.name, success=False, latency_ms=0)
                last_error = str(exc)

        return "", {
            "attempts": [a.__dict__ for a in attempts],
            "cache_hit": False,
            "provider": None,
            "model": None,
            "saved_cost_usd": 0.0,
            "saved_tokens": 0,
            "route_reason": f"failed_after_failover: {last_error}" if last_error else "failed_after_failover",
        }

    @staticmethod
    def _extract_content(response: Any) -> str:
        try:
            return response["choices"][0]["message"]["content"]
        except Exception:
            return str(response) if response else ""

    @staticmethod
    def _cost(provider, input_tokens: int, output_tokens: int) -> float:
        total_tokens = input_tokens + output_tokens
        return total_tokens / 1000 * getattr(provider, "cost_per_1k_tokens_usd", 0.0)
