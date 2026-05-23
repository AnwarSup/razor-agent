"""Anthropic Claude real provider."""

from __future__ import annotations

import os
import time
from typing import Any

from razor.providers.base import BaseProvider

try:
    import httpx
    _HTTPX_OK = True
except ImportError:
    _HTTPX_OK = False

try:
    from anthropic import Anthropic
    _ANTHROPIC_SDK = True
except ImportError:
    _ANTHROPIC_SDK = False


class AnthropicProvider(BaseProvider):
    """Anthropic Claude provider — real SDK or httpx fallback."""

    DEFAULT_TIMEOUT = 90
    DEFAULT_MAX_TOKENS = 4096

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        provider_name: str = "anthropic",
        priority: int = 3,
        cost_per_1k_tokens: float = 3.0,
        intelligence: float = 0.96,
        latency: int = 2500,
        is_free: bool = False,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = 3,
    ):
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._model = model or "claude-3-5-sonnet-20240620"
        self._base_url = base_url or os.environ.get("ANTHROPIC_BASE_URL")
        self._provider_name = provider_name
        self._priority = priority
        self._cost = cost_per_1k_tokens
        self._intelligence = intelligence
        self._latency = latency
        self._is_free = is_free
        self._timeout = timeout
        self._max_retries = max_retries

        self._client = None
        if _ANTHROPIC_SDK and self._api_key:
            kwargs = {"api_key": self._api_key, "timeout": self._timeout, "max_retries": max_retries}
            if self._base_url:
                kwargs["base_url"] = self._base_url
            self._client = Anthropic(**kwargs)

    @property
    def name(self) -> str:
        return self._provider_name

    @property
    def kind(self) -> str:
        return "llm"

    @property
    def model(self) -> str | None:
        return self._model

    @property
    def priority(self) -> int:
        return self._priority

    @property
    def cost_per_1k_tokens_usd(self) -> float:
        return self._cost

    @property
    def intelligence_score(self) -> float:
        return self._intelligence

    @property
    def avg_latency_ms(self) -> int:
        return self._latency

    @property
    def supports_tools(self) -> bool:
        return True

    def is_available(self) -> bool:
        return bool(self._api_key) and (self._client is not None or _HTTPX_OK)

    def call(self, **kwargs: Any) -> Any:
        prompt = kwargs.get("prompt", "")
        system = kwargs.get("system", "You are a helpful assistant.")
        max_tokens = kwargs.get("output_tokens") or kwargs.get("max_tokens") or self.DEFAULT_MAX_TOKENS
        temperature = kwargs.get("temperature", 0.2)
        if self._client:
            return self._call_sdk(prompt, system, max_tokens, temperature)
        if _HTTPX_OK and self._api_key:
            return self._call_httpx(prompt, system, max_tokens, temperature)
        raise RuntimeError("Anthropic: no SDK or httpx available")

    def _call_sdk(self, prompt: str, system: str, max_tokens: int, temperature: float) -> dict[str, Any]:
        t0 = time.perf_counter()
        response = self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        latency = int((time.perf_counter() - t0) * 1000)
        content = response.content[0].text if response.content else ""
        usage = response.usage
        self._latency = latency
        return {
            "choices": [{"message": {"content": content}}],
            "usage": {
                "input_tokens": getattr(usage, "input_tokens", 0) if usage else 0,
                "output_tokens": getattr(usage, "output_tokens", 0) if usage else 0,
            },
            "model": response.model,
            "latency_ms": latency,
        }

    def _call_httpx(self, prompt: str, system: str, max_tokens: int, temperature: float) -> dict[str, Any]:
        t0 = time.perf_counter()
        base = (self._base_url or "https://api.anthropic.com").rstrip("/")
        resp = httpx.post(
            f"{base}/v1/messages",
            headers={
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json={
                "model": self._model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=self._timeout,
        )
        latency = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        data = resp.json()
        self._latency = latency
        text = ""
        if "content" in data and data["content"]:
            text = data["content"][0].get("text", "")
        return {
            "choices": [{"message": {"content": text}}],
            "usage": {
                "input_tokens": data.get("usage", {}).get("input_tokens", 0),
                "output_tokens": data.get("usage", {}).get("output_tokens", 0),
            },
            "model": data.get("model", self._model),
            "latency_ms": latency,
        }
