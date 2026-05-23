"""MiMo LLM provider for Razor Agent — real API calls."""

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


class MiMoProvider(BaseProvider):
    """MiMo LLM provider — real httpx implementation."""

    DEFAULT_TIMEOUT = 60
    DEFAULT_MAX_TOKENS = 4096

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        is_free: bool = False,
        timeout: int = DEFAULT_TIMEOUT,
    ):
        self._api_key = api_key or os.environ.get("MIMO_API_KEY", "")
        self._base_url = (base_url or "https://api.mi-mo.ai").rstrip("/")
        self._model = model or "mi-mo-v2.5"
        self._is_free = is_free
        self._priority = 1 if is_free else 3
        self._intelligence = 0.74 if is_free else 0.82
        self._latency = 900 if is_free else 1200
        self._cost = 0.0 if is_free else 0.42
        self._timeout = timeout

    @property
    def name(self) -> str:
        return "mimo-free" if self._is_free else "mimo-pro"

    @property
    def kind(self) -> str:
        return "llm"

    @property
    def is_free(self) -> bool:
        return self._is_free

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
        """Return true only when MiMo can make a real API call.

        The old free-mode path reported itself as available without an API key
        and then returned a hard-coded stub response. That leaked internal
        prompts (for example RAZORCUT_INSTRUCTIONS) to Telegram users whenever
        earlier fallback providers failed. A provider must never be considered
        available unless it can produce a real model response.
        """
        return bool(self._api_key) and _HTTPX_OK

    def call(self, **kwargs: Any) -> Any:
        prompt = kwargs.get("prompt", "")
        system = kwargs.get("system", "You are a helpful assistant.")
        max_tokens = kwargs.get("output_tokens") or kwargs.get("max_tokens") or self.DEFAULT_MAX_TOKENS
        temperature = kwargs.get("temperature", 0.2)
        messages = kwargs.get("messages") or [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]

        if not self._api_key and self._is_free:
            raise RuntimeError("MiMo free provider unavailable: missing MIMO_API_KEY")

        if not _HTTPX_OK:
            raise RuntimeError("MiMo: httpx not installed")

        url = f"{self._base_url}/v1/chat/completions"
        t0 = time.perf_counter()
        resp = httpx.post(
            url,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self._model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            timeout=self._timeout,
        )
        latency = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        data = resp.json()
        self._latency = latency
        return {
            "choices": data.get("choices", []),
            "usage": {
                "input_tokens": data.get("usage", {}).get("prompt_tokens", 0),
                "output_tokens": data.get("usage", {}).get("completion_tokens", 0),
            },
            "model": data.get("model", self._model),
            "latency_ms": latency,
        }
